"""Manual calibration exports reusable detector inputs without GUI automation."""

from copy import deepcopy
import json

import cv2
import numpy as np
import pytest

from backend.scripts.calibrate_draft_panels import load_calibration_profiles, save_calibration, slot_rectangles
from backend.services.data.adaptive_pick_panels import AdaptiveLayoutController, locate_pick_panels


def test_saved_manual_profile_is_reusable_and_preserves_other_regions(tmp_path):
    frame = np.full((600, 1000, 3), 35, np.uint8)
    panels = {"blue": [40, 390, 350, 150], "red": [610, 390, 350, 150]}
    for x, y, width, height in panels.values():
        cv2.rectangle(frame, (x, y), (x + width, y + height), (240,) * 3, 2)
        for index in range(1, 5):
            boundary = x + width * index // 5
            cv2.line(frame, (boundary, y), (boundary, y + height), (240,) * 3, 2)
    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), frame)
    profiles = {"other_region": {"version": "untouched"}, "pilot": {
        "identity_mode": "visual_reference", "recognition_threshold": .72,
        "adaptive_panels": {"enabled": False, "minimum_confidence": .75},
        "layout": {"completion": {"anchor_threshold": .75},
                   "adaptive_panels": {"enabled": False}},
    }}
    before = deepcopy(profiles)
    output = tmp_path / "calibrated-v1.json"

    save_calibration(source, output, profiles, "pilot", panels,
                     {"blue": "horizontal", "red": "horizontal"},
                     {"blue": "forward", "red": "reverse"}, {}, "synthetic",
                     structural_grids=panels)

    exported = json.loads(output.read_text(encoding="utf-8"))
    assert profiles == before
    assert exported["other_region"] == {"version": "untouched"}
    profile = exported["pilot"]
    assert profile["recognition_threshold"] == .72
    assert profile["layout"]["completion"]["anchor_threshold"] == .75
    assert profile["layout"]["slots"]["red_pick1"] == [.89, .65, .07, .25]
    assert profile["layout"]["pick_panels"]["red"]["structural_grid"] == [0, 0, 1, 1]
    assert profile["layout"]["pick_panels"]["red"]["slot_crops"]["red_pick1"] == [.8, 0, .2, 1]
    assert profile["slot_semantics"] == "chronology_unknown"
    assert profile["layout"]["adaptive_panels"] == profile["adaptive_panels"]
    assert profile["layout"]["adaptive_panels"]["enabled"] is True
    result = locate_pick_panels(frame, profile)
    assert result["accepted"], result
    np.testing.assert_allclose(result["slots"]["blue_pick1"], (40, 390, 70, 150), atol=3)
    assert result["chronology_usable"] is False
    rejected = locate_pick_panels(np.full_like(frame, 35), profile)
    assert rejected["accepted"] is False
    assert rejected["slots"] == {}
    with pytest.raises(FileExistsError):
        save_calibration(source, output, profiles, "pilot", panels,
                         {"blue": "horizontal", "red": "horizontal"},
                         {"blue": "forward", "red": "reverse"}, {}, "synthetic",
                         structural_grids=panels)


def test_save_load_preserves_previous_layout_and_adds_a_reusable_provisional_variant(tmp_path):
    image = np.full((600, 1000, 3), 35, np.uint8)
    original = {"coordinate_space": "normalized", "slots": {"old": [0, 0, .1, .1]},
                "slot_mapping_verified": True, "slot_mapping": {"old": "B1"}}
    profiles = {"pilot": {"layout": original, "version": "legacy_v1"}}
    panels = {"blue": [40, 390, 350, 150], "red": [610, 390, 350, 150]}
    for left, top, width, height in panels.values():
        cv2.rectangle(image, (left, top), (left + width, top + height), (240,) * 3, 2)
        for index in range(1, 5):
            cv2.line(image, (left + index * 70, top), (left + index * 70, top + height), (240,) * 3, 2)
    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), image)
    output = tmp_path / "registry.json"

    save_calibration(source, output, profiles, "pilot", panels,
                     {"blue": "horizontal", "red": "horizontal"},
                     {"blue": "forward", "red": "reverse"}, {}, "analysis",
                     structural_grids=panels)
    loaded = load_calibration_profiles(output)
    controller = AdaptiveLayoutController(loaded["pilot"], stable_frames=2)
    controller.observe(image, 0.)
    later = image.copy()
    later[10:20, 10:20] = 80  # A distinct camera/timecode region, outside the grid.
    result = controller.observe(later, 1.)

    assert loaded["pilot"]["layout"] == original
    assert loaded["pilot"]["layouts"]["legacy_v1"] == original
    assert loaded["pilot"]["layouts"]["analysis"]["status"] == "provisional"
    assert "slot_mapping_verified" not in loaded["pilot"]["layouts"]["analysis"]
    assert "slot_mapping" not in loaded["pilot"]["layouts"]["analysis"]
    assert result["accepted"] and result["layout_id"] == "analysis"
    assert result["profile_status"] == "provisional" and not result["chronology_usable"]


def test_manual_export_distinguishes_complete_panels_grid_band_and_portrait_crops(tmp_path):
    frame = np.full((600, 1000, 3), 35, np.uint8)
    panels = {"blue": [40, 200, 350, 350], "red": [610, 200, 350, 350]}
    structural = {"blue": [40, 390, 350, 150], "red": [610, 390, 350, 150]}
    for x, y, width, height in structural.values():
        cv2.rectangle(frame, (x, y), (x + width, y + height), (240,) * 3, 2)
        for index in range(1, 5):
            boundary = x + width * index // 5
            cv2.line(frame, (boundary, y), (boundary, y + height), (240,) * 3, 2)
    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), frame)
    overrides = {
        f"{team}_pick{i + 1}": [left + i * 70 + 10, 230, 50, 100]
        for team, left in (("blue", 40), ("red", 610)) for i in range(5)
    }
    result = save_calibration(
        source, tmp_path / "separate.json", {}, "pilot", panels,
        {"blue": "horizontal", "red": "horizontal"},
        {"blue": "forward", "red": "forward"}, overrides, "separate",
        structural_grids=structural,
    )

    configured = result["pilot"]["layout"]["pick_panels"]["blue"]
    np.testing.assert_allclose(configured["bounds"], [.04, 1 / 3, .35, 7 / 12])
    np.testing.assert_allclose(configured["structural_grid"], [0, 190 / 350, 1, 150 / 350])
    np.testing.assert_allclose(configured["slot_crops"]["blue_pick1"], [10 / 350, 30 / 350, 50 / 350, 100 / 350])
    located = locate_pick_panels(frame, result["pilot"])
    assert located["accepted"], located
    np.testing.assert_allclose(located["panels"]["blue"], panels["blue"], atol=6)
    np.testing.assert_allclose(located["structural_grids"]["blue"], structural["blue"], atol=4)
    np.testing.assert_allclose(located["slots"]["blue_pick1"], overrides["blue_pick1"], atol=4)


def test_vertical_manual_coordinates_and_individual_override():
    slots = slot_rectangles(
        {"blue": [20, 40, 60, 500], "red": [820, 40, 80, 500]},
        {"blue": "vertical", "red": "vertical"},
        {"blue": "forward", "red": "reverse"},
        {"red_pick2": [825, 345, 70, 85]},
    )
    assert slots["blue_pick1"] == [20, 40, 60, 100]
    assert slots["blue_pick5"] == [20, 440, 60, 100]
    assert slots["red_pick1"] == [820, 440, 80, 100]
    assert slots["red_pick2"] == [825, 345, 70, 85]
    assert slots["red_pick5"] == [820, 40, 80, 100]


def test_manual_save_requires_independently_selected_structural_grids(tmp_path):
    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), np.zeros((600, 1000, 3), np.uint8))
    output = tmp_path / "missing-grid.json"

    with pytest.raises(ValueError, match="Explicit structural grid"):
        save_calibration(
            source, output, {}, "pilot",
            {"blue": [40, 390, 350, 150], "red": [610, 390, 350, 150]},
            {"blue": "horizontal", "red": "horizontal"},
            {"blue": "forward", "red": "reverse"}, {}, "no-grid",
        )

    assert not output.exists()


def test_manual_save_rejects_screen_slot_order_reversal_before_writing(tmp_path):
    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), np.zeros((600, 1000, 3), np.uint8))
    output = tmp_path / "bad.json"
    with pytest.raises(ValueError, match="screen-slot order"):
        save_calibration(
            source, output, {}, "pilot",
            {"blue": [40, 390, 350, 150], "red": [610, 390, 350, 150]},
            {"blue": "horizontal", "red": "horizontal"},
            {"blue": "forward", "red": "reverse"},
            {"blue_pick1": [110, 390, 70, 150], "blue_pick2": [40, 390, 70, 150]},
            "bad-order",
        )
    assert not output.exists()


@pytest.mark.parametrize("override", ([float("nan"), 390, 50, 100], [0, 390, 50, 100]))
def test_manual_save_rejects_malformed_or_outside_panel_override(tmp_path, override):
    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), np.zeros((600, 1000, 3), np.uint8))
    output = tmp_path / "bad.json"
    with pytest.raises(ValueError):
        save_calibration(
            source, output, {}, "pilot",
            {"blue": [40, 390, 350, 150], "red": [610, 390, 350, 150]},
            {"blue": "horizontal", "red": "horizontal"},
            {"blue": "forward", "red": "reverse"}, {"blue_pick1": override}, "invalid",
        )
    assert not output.exists()


@pytest.fixture(scope="module")
def tk_app():
    tk = pytest.importorskip("tkinter")
    try:
        app = tk.Tk()
    except tk.TclError as exc:
        if "no display name" in str(exc) or "couldn't connect to display" in str(exc):
            pytest.skip("Tk interaction checks require a local graphical display")
        raise
    app.withdraw()
    yield app
    app.destroy()


def test_session_ui_switches_preloaded_layouts_and_exports_for_existing_pipeline(tmp_path, monkeypatch, tk_app):
    import tkinter as tk
    from tkinter import messagebox
    from backend.scripts.calibrate_draft_panels import CalibrationSessionWindow
    from backend.scripts.capture_complete_drafts import capture_layout

    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), np.full((600, 1000, 3), 35, np.uint8))
    manifest = tmp_path / "session.json"
    candidate = {"coordinate_space": "normalized", "slots": {
        f"{team}_pick{i + 1}": [left + i * .07, .65, .07, .25]
        for team, left in (("blue", .04), ("red", .61)) for i in range(5)
    }}
    manifest.write_text(json.dumps({"output_dir": "completed", "tasks": [
        {"id": "standard", "label": "ID standard", "image": "frame.png",
         "profile_key": "id", "layout_name": "standard", "seed_layout": candidate,
         "metadata": {"tournament": "MPL", "region": "ID", "season": "18", "variant": "standard"}},
        {"id": "analysis", "label": "ID analysis", "image": "frame.png",
         "profile_key": "id", "layout_name": "analysis", "seed_layout": candidate},
    ]}), encoding="utf-8")
    root = tk.Toplevel(tk_app)
    monkeypatch.setattr(messagebox, "askyesno", lambda *args, **kwargs: True)
    try:
        window = CalibrationSessionWindow(root, manifest)
        root.update()
        assert window.task_choice["values"] == ("ID standard", "ID analysis")
        assert "0/2" in window.progress.get()
        window.save()
        root.update()
        assert "1/2" in window.progress.get()
        assert window.task_choice.get() == "ID analysis"
        saved = load_calibration_profiles(window.latest_export)
        variant = capture_layout(saved["id"])["adaptive_panels"]["registry"]["layouts"]["standard"]
        assert variant["calibration"]["source_resolution"] == [1000, 600]
        assert variant["calibration"]["metadata"]["region"] == "ID"
        assert variant["calibration"]["source_pixel_slots"]["blue_pick1"] == [40, 390, 70, 150]
        assert variant["calibration"]["chronology_usable"] is False
    finally:
        root.destroy()
    reopened_root = tk.Toplevel(tk_app)
    try:
        reopened = CalibrationSessionWindow(reopened_root, manifest)
        reopened_root.update()
        assert "1/2" in reopened.progress.get()
        assert "standard" in reopened.profiles["id"]["layouts"]
    finally:
        reopened_root.destroy()


def test_session_keeps_unconfirmed_edits_when_closed_before_first_confirmation(tmp_path, tk_app):
    import tkinter as tk
    from backend.scripts.calibrate_draft_panels import CalibrationSessionWindow

    image = tmp_path / "frame.png"
    assert cv2.imwrite(str(image), np.zeros((600, 1000, 3), np.uint8))
    manifest = tmp_path / "session.json"
    manifest.write_text(json.dumps({"output_dir": "completed", "tasks": [{
        "id": "custom", "label": "Custom", "image": "frame.png", "profile_key": "custom", "layout_name": "standard"
    }]}), encoding="utf-8")
    root = tk.Toplevel(tk_app)
    window = CalibrationSessionWindow(root, manifest)
    root.update()
    for entry, value in zip(window.coordinates, (30, 450, 60, 100)):
        entry.set(value)
    window.apply_coordinates()
    window.close()
    root = tk.Toplevel(tk_app)
    try:
        reopened = CalibrationSessionWindow(root, manifest)
        root.update()
        assert tuple(v.get() for v in reopened.coordinates) == ("30", "450", "60", "100")
        assert "0/1" in reopened.progress.get()
        assert not list((tmp_path / "completed").glob("capture-profiles-*.json"))
    finally:
        root.destroy()


def test_editing_confirmed_layout_requires_confirmation_again(tmp_path, monkeypatch, tk_app):
    import tkinter as tk
    from tkinter import messagebox
    from backend.scripts.calibrate_draft_panels import CalibrationSessionWindow

    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), np.zeros((600, 1000, 3), np.uint8))
    manifest = tmp_path / "session.json"
    manifest.write_text(json.dumps({"tasks": [{"id": "one", "label": "One", "image": "frame.png",
                                             "profile_key": "one", "layout_name": "standard"}]}), encoding="utf-8")
    monkeypatch.setattr(messagebox, "askyesno", lambda *args, **kwargs: True)
    root = tk.Toplevel(tk_app)
    try:
        window = CalibrationSessionWindow(root, manifest)
        root.update()
        window.save()
        root.update()
        assert "1/1" in window.progress.get()
        window.coordinates[0].set("1")
        window.apply_coordinates()
        assert "0/1" in window.progress.get()
        window.undo()
        window.save()
        assert "1/1" in window.progress.get()
        assert len(list((tmp_path / "completed").glob("capture-profiles-*.json"))) == 2
    finally:
        root.destroy()


def test_tk_drag_draw_move_resize_zoom_and_undo_preserve_source_pixels(tmp_path, tk_app):
    import tkinter as tk
    from backend.scripts.calibrate_draft_panels import CalibrationWindow

    image = tmp_path / "frame.png"
    frame = np.zeros((600, 1000, 3), np.uint8)
    frame[390:540, 40:110] = (20, 80, 200)
    assert cv2.imwrite(str(image), frame)
    slots = {f"{team}_pick{i + 1}": [left + i * .07, .65, .07, .25]
             for team, left in (("blue", .04), ("red", .61)) for i in range(5)}
    root = tk.Toplevel(tk_app)
    try:
        window = CalibrationWindow(root, image, {"pilot": {"layout": {"coordinate_space": "normalized", "slots": slots}}},
                                   "pilot", tmp_path / "saved.json", "manual")
        root.update()
        window.zoom.set("100%")
        window.set_zoom()
        root.update()
        before = str(window.preview_labels[0]["image"])
        window.redraw()
        for event, x, y in (("<ButtonPress-1>", 45, 400), ("<B1-Motion>", 95, 520), ("<ButtonRelease-1>", 95, 520)):
            window.canvas.event_generate(event, x=x, y=y)
            root.update()
        assert window.target.get() == "blue_pick2"
        window.select("blue_pick1")
        assert tuple(v.get() for v in window.coordinates) == ("45", "400", "50", "120")
        assert str(window.preview_labels[0]["image"]) != before
        window.undo()
        assert tuple(v.get() for v in window.coordinates) == ("40", "390", "70", "150")
        for event, x, y in (("<ButtonPress-1>", 75, 450), ("<B1-Motion>", 85, 455), ("<ButtonRelease-1>", 85, 455)):
            window.canvas.event_generate(event, x=x, y=y)
            root.update()
        assert tuple(v.get() for v in window.coordinates) == ("50", "395", "70", "150")
        window.undo()
        for event, x, y in (("<ButtonPress-1>", 110, 540), ("<B1-Motion>", 100, 530), ("<ButtonRelease-1>", 100, 530)):
            window.canvas.event_generate(event, x=x, y=y)
            root.update()
        assert tuple(v.get() for v in window.coordinates) == ("40", "390", "60", "140")
        window.zoom.set("200%")
        window.set_zoom()
        root.update()
        assert tuple(v.get() for v in window.coordinates) == ("40", "390", "60", "140")
    finally:
        root.destroy()


def test_adjusted_portrait_expands_derived_panel_without_moving_other_slots(tmp_path, monkeypatch, tk_app):
    import tkinter as tk
    from tkinter import messagebox
    from backend.scripts.calibrate_draft_panels import CalibrationSessionWindow
    from backend.scripts.capture_complete_drafts import capture_layout

    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), np.zeros((600, 1000, 3), np.uint8))
    seed = {"coordinate_space": "normalized", "slots": {
        f"{team}_pick{i + 1}": [left + i * .07, .65, .07, .25]
        for team, left in (("blue", .04), ("red", .61)) for i in range(5)
    }}
    manifest = tmp_path / "session.json"
    manifest.write_text(json.dumps({"tasks": [{"id": "one", "label": "One", "image": "frame.png",
        "profile_key": "one", "layout_name": "standard", "seed_layout": seed}]}), encoding="utf-8")
    monkeypatch.setattr(messagebox, "askyesno", lambda *args, **kwargs: True)
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **kwargs: errors.append(args))
    root = tk.Toplevel(tk_app)
    try:
        window = CalibrationSessionWindow(root, manifest)
        root.update()
        window.coordinates[0].set("30")
        window.coordinates[2].set("70")
        window.apply_coordinates()
        window.save()
        assert not errors
        saved = load_calibration_profiles(window.latest_export)
        variant = capture_layout(saved["one"])["adaptive_panels"]["registry"]["layouts"]["standard"]
        assert variant["calibration"]["source_pixel_slots"]["blue_pick1"] == [30, 390, 70, 150]
        assert variant["calibration"]["source_pixel_slots"]["blue_pick2"] == [110, 390, 70, 150]
        assert variant["calibration"]["source_pixel_panels"]["blue"][0] == 30
    finally:
        root.destroy()


def test_session_rejects_duplicate_variant_destinations(tmp_path, tk_app):
    import tkinter as tk
    from backend.scripts.calibrate_draft_panels import CalibrationSessionWindow

    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), np.zeros((600, 1000, 3), np.uint8))
    manifest = tmp_path / "session.json"
    manifest.write_text(json.dumps({"tasks": [
        {"id": "a", "label": "First", "image": "frame.png", "profile_key": "mpl", "layout_name": "standard"},
        {"id": "b", "label": "Second", "image": "frame.png", "profile_key": "mpl", "layout_name": "standard"},
    ]}), encoding="utf-8")
    root = tk.Toplevel(tk_app)
    try:
        with pytest.raises(ValueError, match="destination"):
            CalibrationSessionWindow(root, manifest)
    finally:
        root.destroy()


def test_new_layout_rejects_an_existing_destination_without_adding_a_task(tmp_path, monkeypatch, tk_app):
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog
    from backend.scripts.calibrate_draft_panels import CalibrationSessionWindow

    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), np.zeros((600, 1000, 3), np.uint8))
    manifest = tmp_path / "session.json"
    metadata = {"tournament": "MPL", "region": "ID", "season": "18", "variant": "standard"}
    manifest.write_text(json.dumps({"tasks": [{"id": "a", "label": "First", "image": "frame.png",
        "profile_key": "mpl", "layout_name": "standard", "metadata": metadata}]}), encoding="utf-8")
    answers = iter(("Second", "MPL", "ID", "18", "standard"))
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **kwargs: str(source))
    monkeypatch.setattr(simpledialog, "askstring", lambda *args, **kwargs: next(answers))
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **kwargs: errors.append(args))
    root = tk.Toplevel(tk_app)
    try:
        window = CalibrationSessionWindow(root, manifest)
        root.update()
        window.new_task()
        root.update()
        assert errors and "already exists" in errors[0][0]
        assert window.task_choice["values"] == ("First",)
        assert "0/1" in window.progress.get()
    finally:
        root.destroy()


def test_session_reopens_latest_own_checkpoint_when_another_session_saves_later(tmp_path, monkeypatch, tk_app):
    import tkinter as tk
    from tkinter import messagebox
    from backend.scripts.calibrate_draft_panels import CalibrationSessionWindow

    source = tmp_path / "frame.png"
    assert cv2.imwrite(str(source), np.zeros((600, 1000, 3), np.uint8))
    manifests = []
    for name in ("first", "second"):
        manifest = tmp_path / f"{name}.json"
        manifest.write_text(json.dumps({"output_dir": "shared", "tasks": [{
            "id": name, "label": name, "image": "frame.png", "profile_key": name, "layout_name": "standard"
        }]}), encoding="utf-8")
        manifests.append(manifest)
    monkeypatch.setattr(messagebox, "askyesno", lambda *args, **kwargs: True)
    for manifest in manifests:
        root = tk.Toplevel(tk_app)
        window = CalibrationSessionWindow(root, manifest)
        root.update()
        window.coordinates[2].set("70")
        window.apply_coordinates()
        window.save()
        root.update()
        window.close()
    root = tk.Toplevel(tk_app)
    try:
        reopened = CalibrationSessionWindow(root, tmp_path / "unused" / ".." / "first.json")
        root.update()
        assert "1/1" in reopened.progress.get()
        assert tuple(v.get() for v in reopened.coordinates) == ("0", "450", "70", "120")
        assert set(load_calibration_profiles(reopened.latest_export)) == {"first"}
    finally:
        root.destroy()
