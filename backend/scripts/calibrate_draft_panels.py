"""Calibrate reusable draft layouts locally from saved development screenshots.

Run --session prepared-session.json for a preloaded queue with versioned exports.
Single-frame usage remains --image frame.png --profile-key REGION --output NEW.json.
Tkinter supplies the GUI; OpenCV is used only for image decoding and resizing.
"""

from __future__ import annotations

import argparse
import base64
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

import cv2


TEAMS = ("blue", "red")
SLOTS = tuple(f"{team}_pick{i}" for team in TEAMS for i in range(1, 6))


def load_calibration_profiles(path):
    """Load existing capture profiles, including their optional layouts registry."""
    payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("Profiles must contain an object")
    return payload


def slot_rectangles(panels, arrangements, directions, overrides):
    """Subdivide panel xywh rectangles, preserving explicit screen-slot order."""
    slots = {}
    for team in TEAMS:
        x, y, width, height = panels[team]
        horizontal = arrangements[team] == "horizontal"
        if arrangements[team] not in ("horizontal", "vertical"):
            raise ValueError("Arrangement must be horizontal or vertical")
        if directions[team] not in ("forward", "reverse"):
            raise ValueError("Screen-slot direction must be forward or reverse")
        for i in range(5):
            position = i if directions[team] == "forward" else 4 - i
            slot = f"{team}_pick{i + 1}"
            slots[slot] = list(overrides.get(slot, (
                x + position * width / 5 if horizontal else x,
                y if horizontal else y + position * height / 5,
                width / 5 if horizontal else width,
                height if horizontal else height / 5,
            )))
    return slots


def _validate_rect(rect, width, height):
    if len(rect) != 4 or not all(math.isfinite(float(v)) for v in rect):
        raise ValueError("Rectangles need four finite xywh coordinates")
    x, y, w, h = rect
    if min(w, h) < 1 or x < 0 or y < 0 or x + w > width + 1e-6 or y + h > height + 1e-6:
        raise ValueError("Every rectangle must be nonempty and inside the screenshot")


def _relative_rectangle(rect, panel):
    x, y, width, height = rect
    px, py, panel_width, panel_height = panel
    return [round((x - px) / panel_width, 10), round((y - py) / panel_height, 10),
            round(width / panel_width, 10), round(height / panel_height, 10)]


def _panel_rectangle(relative, panel):
    x, y, width, height = relative
    px, py, panel_width, panel_height = panel
    return [px + x * panel_width, py + y * panel_height,
            width * panel_width, height * panel_height]


def save_calibration(image_path, output_path, profiles, profile_key, panels,
                     arrangements, directions, overrides, layout_name, *, structural_grids=None,
                     metadata=None, replace_layout=False):
    """Save a new profiles file; source data and existing output are never replaced."""
    image_path, output_path = Path(image_path), Path(output_path)
    frame = cv2.imread(str(image_path))
    if frame is None:
        raise ValueError("Unreadable screenshot")
    if not profile_key.strip() or not layout_name.strip():
        raise ValueError("Profile key and layout name are required")
    height, width = frame.shape[:2]
    slots = slot_rectangles(panels, arrangements, directions, overrides)
    for rect in (*panels.values(), *slots.values()):
        _validate_rect(rect, width, height)
    for slot, (x, y, w, h) in slots.items():
        px, py, pw, ph = panels[slot.split("_")[0]]
        if x < px or y < py or x + w > px + pw + 1e-6 or y + h > py + ph + 1e-6:
            raise ValueError("Individual slot overrides must remain inside their panel")
    for team in TEAMS:
        axis = 0 if arrangements[team] == "horizontal" else 1
        centers = [slots[f"{team}_pick{i}"][axis] + slots[f"{team}_pick{i}"][axis + 2] / 2
                   for i in range(1, 6)]
        sign = 1 if directions[team] == "forward" else -1
        if any((right - left) * sign <= 0 for left, right in zip(centers, centers[1:])):
            raise ValueError("Individual overrides must preserve the selected screen-slot order")
    for index, first in enumerate(SLOTS):
        x, y, w, h = slots[first]
        for second in SLOTS[index + 1:]:
            a, b, c, d = slots[second]
            if min(x + w, a + c) - max(x, a) > .01 and min(y + h, b + d) - max(y, b) > .01:
                raise ValueError("Slot rectangles must not overlap")
    if not isinstance(structural_grids, dict) or set(structural_grids) != set(TEAMS):
        raise ValueError("Explicit structural grid rectangles are required for both teams")
    for team, rectangle in structural_grids.items():
        _validate_rect(rectangle, width, height)
        relative = _relative_rectangle(rectangle, panels[team])
        if min(relative[:2]) < 0 or relative[0] + relative[2] > 1 + 1e-9 or relative[1] + relative[3] > 1 + 1e-9:
            raise ValueError("Each structural grid must remain inside its complete panel")

    def normalized(rect):
        x, y, w, h = rect
        return [round(x / width, 10), round(y / height, 10),
                round(w / width, 10), round(h / height, 10)]

    digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
    created = datetime.now(timezone.utc).isoformat()
    payload = deepcopy(profiles)
    profile = payload.setdefault(profile_key, {})
    previous = deepcopy(profile)
    variants = deepcopy(profile.get("layouts", {}))
    if not isinstance(variants, dict):
        raise ValueError("The layouts registry must be an object")
    if layout_name in variants and not replace_layout:
        raise ValueError("Layout name already exists; choose a new calibration name")
    previous_layout = previous.get("layout", {})
    if previous_layout.get("slots") and not variants:
        previous_name = previous.get("calibration", {}).get("layout_name", previous.get("version", "legacy"))
        if previous_name == layout_name and not replace_layout:
            raise ValueError("Layout name already exists; choose a new calibration name")
        variants[previous_name] = deepcopy(previous_layout)
    profile["version"] = f"{layout_name}_manual_{created}_{digest[:8]}"
    profile["slot_semantics"] = "chronology_unknown"
    layout = profile.setdefault("layout", {})
    layout.pop("slot_mapping_verified", None)
    layout.pop("slot_mapping", None)
    layout.update(coordinate_space="normalized", aspect_ratio=[width, height],
                  slots={**layout.get("slots", {}), **{s: normalized(r) for s, r in slots.items()}})
    anchors = []
    for team, (x, y, w, h) in structural_grids.items():
        # Only a thin structural border band becomes a supplementary legacy anchor.
        band_height = max(1, min(3, round(h * .03)))
        for edge, top in (("top", y), ("bottom", y + h - band_height)):
            rect = [x, top, w, band_height]
            a, b, c, d = (round(v) for v in rect)
            crop = frame[b:b + d, a:a + c]
            gray = cv2.cvtColor(cv2.resize(crop, (9, 8)), cv2.COLOR_BGR2GRAY)
            bits = (gray[:, 1:] > gray[:, :-1]).flatten()
            value = sum(int(bit) << i for i, bit in enumerate(bits))
            anchors.append({"name": f"{team}_panel_{edge}", "bounds": normalized(rect),
                            "hashes": [f"{value:016x}"], "kind": "panel_border",
                            "supplementary_only": True})
    layout["anchors"] = anchors
    layout["pick_panels"] = {
        team: {"bounds": normalized(panels[team]), "arrangement": arrangements[team],
               "screen_slot_direction": directions[team],
               "structural_grid": _relative_rectangle(structural_grids[team], panels[team]),
               "slot_crops": {
                   slot: _relative_rectangle(slots[slot], panels[team])
                   for slot in SLOTS if slot.startswith(team + "_")
               }} for team in TEAMS
    }
    settings = {"minimum_confidence": .75, "minimum_margin": .04,
                "scale_range": [.55, 1.5], **profile.get("adaptive_panels", {}),
                **layout.get("adaptive_panels", {}), "enabled": True}
    layout["adaptive_panels"] = settings
    profile["adaptive_panels"] = dict(settings)
    profile["calibration"] = {
        "version": 2, "method": "manual_rectangles", "layout_name": layout_name,
        "created_at": created, "source_frame_sha256": digest,
        "source_resolution": [width, height], "coordinate_space": "full_frame_normalized",
        "screen_slot_semantics": "unordered_positions", "chronology_usable": False,
        "individual_slot_overrides": sorted(overrides),
        "panel_model": "complete_panel_with_relative_structural_grid_and_slot_crops",
        "reuse_requires_structural_revalidation": True,
        "geometry_confirmed_by_user": True,
        "source_path": str(image_path.resolve()),
        "source_pixel_panels": deepcopy(panels),
        "source_pixel_structural_grids": deepcopy(structural_grids),
        "source_pixel_slots": {s: [round(v, 6) for v in r] for s, r in slots.items()},
        "orientation": {t: {"arrangement": arrangements[t], "direction": directions[t]} for t in TEAMS},
        "screen_position_mapping": {s: s for s in SLOTS},
        "slot_mapping_verified": False,
        "metadata": deepcopy(metadata or {}),
    }
    layout["status"] = "provisional"
    layout["calibration"] = deepcopy(profile["calibration"])
    variants[layout_name] = deepcopy(layout)
    profile["layouts"] = variants
    if previous_layout.get("slots"):
        # Legacy consumers retain their calibrated default while the controller
        # can validate the newly added variant across subsequent frames.
        profile["layout"] = previous_layout
        profile["version"] = previous.get("version", profile["version"])
        if "calibration" in previous:
            profile["calibration"] = previous["calibration"]
    # Exclusive create protects both earlier calibration versions and input profiles.
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, allow_nan=False)
        stream.write("\n")
    return payload


class CalibrationWindow:
    """One screenshot, two panels, ten editable screen slots and a live preview."""

    def __init__(self, root, image_path, profiles, profile_key, output_path, layout_name):
        import tkinter as tk
        from tkinter import ttk

        self.tk, self.root = tk, root
        self.image_path, self.profiles = Path(image_path), profiles
        self.profile_key, self.output_path, self.layout_name = profile_key, Path(output_path), layout_name
        self.metadata = {}
        self.undo_stack, self.reviewed_slots = [], set()
        self.redrawing = False
        self.frame = cv2.imread(str(image_path))
        if self.frame is None:
            raise ValueError("Unreadable screenshot")
        self.height, self.width = self.frame.shape[:2]
        self.scale = min(1., 1120 / self.width, 600 / self.height)
        self.panels = {"blue": [0., self.height * .75, self.width * .4, self.height * .2],
                       "red": [self.width * .6, self.height * .75, self.width * .4, self.height * .2]}
        self.arrangements = {team: tk.StringVar(value="horizontal") for team in TEAMS}
        self.directions = {"blue": tk.StringVar(value="forward"), "red": tk.StringVar(value="reverse")}
        self.overrides = {}
        self.structural_grids = {}
        profile = profiles.get(profile_key, {})
        self._load_existing(profile)
        for team in TEAMS:
            self.structural_grids.setdefault(team, list(self.panels[team]))
        self.initial_state = self.snapshot()
        root.title("ML² draft-panel calibration — screen positions, chronology unknown")
        root.geometry("1450x950")
        root.minsize(1024, 760)
        self.session_bar = ttk.Frame(root)
        self.session_bar.pack(fill="x", padx=8, pady=4)
        ttk.Label(root, text="Draw each complete panel, its structural grid band, and portrait crops separately. "
                  "The grid band must show six separators/outer edges and both row borders. "
                  "Blue/red 1–5 are physical screen positions, not pick order. "
                  "Drag inside to move; drag a corner to resize; use Redraw for a new box.",
                  wraplength=1400).pack(padx=8, pady=4)
        controls = ttk.Frame(root)
        controls.pack(fill="x", padx=8)
        self.target = tk.StringVar(value=SLOTS[0])
        self.target_choice = ttk.Combobox(controls, textvariable=self.target,
                     values=[*SLOTS, "blue panel", "red panel", "blue structural grid", "red structural grid"],
                     state="readonly", width=22)
        self.target_choice.pack(side="left")
        self.target_choice.bind("<<ComboboxSelected>>", lambda event: self.refresh())
        self.orientation_choices = []
        for team in TEAMS:
            ttk.Label(controls, text=f"  {team}:").pack(side="left")
            for value, choices in ((self.arrangements[team], ["horizontal", "vertical"]),
                                   (self.directions[team], ["forward", "reverse"])):
                box = ttk.Combobox(controls, textvariable=value, values=choices, state="readonly", width=11)
                box.pack(side="left")
                self.orientation_choices.append(box)
                box.bind("<<ComboboxSelected>>", lambda event, t=team: self.reset_overrides(t))
        ttk.Button(controls, text="Confirm / save new profile", command=self.save).pack(side="right")
        edits = ttk.Frame(root)
        edits.pack(fill="x", padx=8, pady=4)
        for title, command in (("Redraw", self.redraw), ("Undo", self.undo),
                               ("Reset candidate", self.reset), ("Distribute team", self.distribute),
                               ("Next slot", self.next_slot), ("Import profile…", self.import_profile)):
            ttk.Button(edits, text=title, command=command).pack(side="left", padx=2)
        self.auto_advance = tk.BooleanVar(value=True)
        ttk.Checkbutton(edits, text="Advance after draw", variable=self.auto_advance).pack(side="left", padx=6)
        self.zoom = tk.StringVar(value="Fit")
        zoom = ttk.Combobox(edits, textvariable=self.zoom, values=["Fit", "50%", "75%", "100%", "150%", "200%"],
                           state="readonly", width=7)
        zoom.pack(side="right")
        zoom.bind("<<ComboboxSelected>>", lambda event: self.set_zoom())
        coords = ttk.Frame(root)
        coords.pack(fill="x", padx=8)
        ttk.Label(coords, text="Original-image pixels (x, y, width, height):").pack(side="left")
        self.coordinates = [tk.StringVar() for _ in range(4)]
        for variable in self.coordinates:
            ttk.Entry(coords, textvariable=variable, width=9).pack(side="left", padx=2)
        ttk.Button(coords, text="Apply coordinates", command=self.apply_coordinates).pack(side="left")
        ttk.Label(coords, text="Zoom and scroll for precision. Candidate grids need visual review.").pack(side="right")
        area = ttk.Frame(root)
        area.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas = tk.Canvas(area, width=1120, height=600, highlightthickness=0, background="#181c22")
        xbar = ttk.Scrollbar(area, orient="horizontal", command=self.canvas.xview)
        ybar = ttk.Scrollbar(area, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        xbar.grid(row=1, column=0, sticky="ew")
        ybar.grid(row=0, column=1, sticky="ns")
        area.rowconfigure(0, weight=1)
        area.columnconfigure(0, weight=1)
        self.canvas.bind("<Configure>", lambda event: self.set_zoom() if self.zoom.get() == "Fit" else None)
        self.preview = ttk.Frame(root)
        self.preview.pack(fill="x", padx=8)
        self.preview_labels = []
        for slot in SLOTS:
            label = ttk.Label(self.preview, text=slot, compound="top")
            label.pack(side="left", padx=3)
            label.bind("<Button-1>", lambda event, name=slot: self.select(name))
            self.preview_labels.append(label)
        self.status = tk.StringVar(value=f"Source {self.width}×{self.height}; candidate panel/grid boxes are prefilled. "
                                  "Inspect all ten previews. Identity and chronology stay unverified.")
        ttk.Label(root, textvariable=self.status).pack(padx=8, pady=4)
        for event, callback in (("<ButtonPress-1>", self.press), ("<B1-Motion>", self.drag),
                                ("<ButtonRelease-1>", self.release)):
            self.canvas.bind(event, callback)
        self.gesture = None
        root.bind("<Control-z>", lambda event: self.undo())
        self.refresh()

    def _load_existing(self, profile):
        layout = profile.get("layout", {})
        slots = layout.get("slots", {})
        if layout.get("coordinate_space") != "normalized":
            return
        for team in TEAMS:
            configured = layout.get("pick_panels", {}).get(team)
            if configured:
                x, y, w, h = configured["bounds"]
                self.panels[team] = [x * self.width, y * self.height, w * self.width, h * self.height]
                self.arrangements[team].set(configured.get("arrangement", "horizontal"))
                self.directions[team].set(configured.get("screen_slot_direction", "forward"))
                if "structural_grid" in configured:
                    self.structural_grids[team] = _panel_rectangle(configured["structural_grid"], self.panels[team])
            elif all(f"{team}_pick{i}" in slots for i in range(1, 6)):
                rects = [slots[f"{team}_pick{i}"] for i in range(1, 6)]
                left, top = min(r[0] for r in rects), min(r[1] for r in rects)
                right, bottom = max(r[0] + r[2] for r in rects), max(r[1] + r[3] for r in rects)
                self.panels[team] = [left * self.width, top * self.height,
                                     (right - left) * self.width, (bottom - top) * self.height]
                axis = 0 if abs(rects[-1][0] - rects[0][0]) >= abs(rects[-1][1] - rects[0][1]) else 1
                self.arrangements[team].set("horizontal" if axis == 0 else "vertical")
                self.directions[team].set("forward" if rects[-1][axis] > rects[0][axis] else "reverse")
            for slot in SLOTS:
                relative_crop = configured.get("slot_crops", {}).get(slot) if configured else None
                if relative_crop is not None:
                    self.overrides[slot] = _panel_rectangle(relative_crop, self.panels[team])
                elif slot.startswith(team) and slot in slots:
                    x, y, w, h = slots[slot]
                    self.overrides[slot] = [x * self.width, y * self.height, w * self.width, h * self.height]

    def slots(self):
        return slot_rectangles(self.panels, {t: v.get() for t, v in self.arrangements.items()},
                               {t: v.get() for t, v in self.directions.items()}, self.overrides)

    def snapshot(self):
        return deepcopy({"panels": self.panels, "structural_grids": self.structural_grids,
                         "overrides": self.overrides, "reviewed_slots": sorted(self.reviewed_slots),
                         "arrangements": {t: v.get() for t, v in self.arrangements.items()},
                         "directions": {t: v.get() for t, v in self.directions.items()}})

    def restore(self, state):
        self.panels, self.structural_grids, self.overrides = (
            deepcopy(state[key]) for key in ("panels", "structural_grids", "overrides"))
        for team in TEAMS:
            self.arrangements[team].set(state["arrangements"][team])
            self.directions[team].set(state["directions"][team])
        self.reviewed_slots = set(state.get("reviewed_slots", []))
        self.refresh()

    def remember(self):
        self.undo_stack.append(self.snapshot())
        self.undo_stack = self.undo_stack[-100:]

    def undo(self):
        if self.undo_stack:
            self.restore(self.undo_stack.pop())
            self.changed()

    def reset(self):
        self.remember()
        self.restore(self.initial_state)
        self.changed()

    def changed(self):
        """Notify a session when geometry changes."""

    def select(self, name):
        self.target.set(name)
        self.refresh()

    def rectangles(self):
        return {**{f"{t} panel": r for t, r in self.panels.items()},
                **{f"{t} structural grid": r for t, r in self.structural_grids.items()}, **self.slots()}

    def set_zoom(self):
        self.scale = (min(max(1, self.canvas.winfo_width()) / self.width,
                          max(1, self.canvas.winfo_height()) / self.height)
                      if self.zoom.get() == "Fit" else float(self.zoom.get().rstrip("%")) / 100)
        self.canvas.configure(scrollregion=(0, 0, self.width * self.scale, self.height * self.scale))
        self.refresh()

    def redraw(self):
        self.redrawing = True
        self.canvas.configure(cursor="crosshair")
        self.status.set("Drag a new rectangle for " + self.target.get() + ".")

    def next_slot(self):
        current = self.target.get()
        start = SLOTS.index(current) + 1 if current in SLOTS else 0
        remaining = [s for s in (*SLOTS[start:], *SLOTS[:start]) if s not in self.reviewed_slots]
        self.select(remaining[0] if remaining else SLOTS[start % len(SLOTS)])

    def apply_coordinates(self):
        from tkinter import messagebox
        try:
            rect = [float(v.get()) for v in self.coordinates]
            _validate_rect(rect, self.width, self.height)
            self.remember()
            self.assign_rectangle(self.target.get(), rect)
        except ValueError as exc:
            messagebox.showerror("Invalid coordinates", str(exc), parent=self.root)

    def distribute(self):
        from tkinter import messagebox
        name = self.target.get()
        if name not in SLOTS:
            self.status.set("Select a portrait slot to distribute its size across that team.")
            return
        team = name.split("_")[0]
        x, y, w, h = self.slots()[name]
        px, py, pw, ph = self.panels[team]
        horizontal = self.arrangements[team].get() == "horizontal"
        gap = (pw - 5 * w) / 4 if horizontal else (ph - 5 * h) / 4
        if gap < -1e-6:
            messagebox.showerror("Size does not fit", "Five copies do not fit in this panel. Resize the slot or panel first.", parent=self.root)
            return
        self.remember()
        for index in range(5):
            position = index if self.directions[team].get() == "forward" else 4 - index
            self.overrides[f"{team}_pick{index + 1}"] = [px + position * (w + gap) if horizontal else x,
                                                         y if horizontal else py + position * (h + gap), w, h]
        self.changed()
        self.refresh()

    def import_profile(self):
        from tkinter import filedialog, messagebox, simpledialog
        filename = filedialog.askopenfilename(parent=self.root, title="Import ML² profile geometry", filetypes=[("JSON profiles", "*.json")])
        if not filename:
            return
        try:
            profiles = load_calibration_profiles(filename)
            key = simpledialog.askstring("Profile", "Profile key (" + ", ".join(profiles) + ")", initialvalue=self.profile_key, parent=self.root)
            if not key:
                return
            profile = profiles[key]
            variants = profile.get("layouts", {})
            variant = simpledialog.askstring("Variant", "Variant, or blank for default (" + ", ".join(variants) + ")", initialvalue="", parent=self.root)
            if variant is None:
                return
            layout = variants[variant] if variant else profile["layout"]
            self.remember()
            self.overrides, self.structural_grids = {}, {}
            self._load_existing({"layout": layout})
            for team in TEAMS:
                self.structural_grids.setdefault(team, list(self.panels[team]))
            self.changed()
            self.refresh()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("Profile not imported", str(exc), parent=self.root)

    def reset_overrides(self, team):
        self.undo_stack.append(deepcopy(self.last_rendered_state))
        self.overrides = {s: r for s, r in self.overrides.items() if not s.startswith(team)}
        self.changed()
        self.refresh()

    def photo(self, image, width, height):
        scale = min(width / image.shape[1], height / image.shape[0])
        resized = cv2.resize(image, (max(1, round(image.shape[1] * scale)),
                                     max(1, round(image.shape[0] * scale))))
        success, encoded = cv2.imencode(".png", resized)
        if not success:
            raise ValueError("Could not render screenshot preview")
        return self.tk.PhotoImage(data=base64.b64encode(encoded.tobytes()))

    def refresh(self):
        self.canvas.delete("all")
        self.background = self.photo(self.frame, self.width * self.scale, self.height * self.scale)
        self.canvas.create_image(0, 0, image=self.background, anchor="nw")
        rectangles = self.rectangles()
        for name, rect in rectangles.items():
            x, y, w, h = (v * self.scale for v in rect)
            color = "#e8d43b" if "structural grid" in name else "#00c7ff" if name.startswith("blue") else "#ff4060"
            self.canvas.create_rectangle(x, y, x + w, y + h, outline=color,
                                         width=3 if name == self.target.get() else 1)
            self.canvas.create_text(x + 2, y + 2, text=name, fill="white", anchor="nw")
            if name == self.target.get():
                for cx, cy in ((x, y), (x + w, y), (x, y + h), (x + w, y + h)):
                    self.canvas.create_rectangle(cx - 4, cy - 4, cx + 4, cy + 4, fill=color, outline="white")
        for variable, value in zip(self.coordinates, rectangles[self.target.get()]):
            variable.set(f"{value:.2f}".rstrip("0").rstrip("."))
        self.preview_images = []
        for label, (slot, rect) in zip(self.preview_labels, self.slots().items()):
            x, y, w, h = (round(v) for v in rect)
            crop = self.frame[max(0, y):min(self.height, y + h), max(0, x):min(self.width, x + w)]
            if crop.size:
                photo = self.photo(crop, 100, 120)
                self.preview_images.append(photo)
                label.configure(image=photo, text=slot)
            else:
                label.configure(image="", text=slot + " (outside image)")
        self.last_rendered_state = self.snapshot()

    def source_point(self, event):
        return (max(0, min(self.width, self.canvas.canvasx(event.x) / self.scale)),
                max(0, min(self.height, self.canvas.canvasy(event.y) / self.scale)))

    def press(self, event):
        point = self.source_point(event)
        name = self.target.get()
        rect = self.rectangles()[name]
        if not self.redrawing and not (rect[0] <= point[0] <= rect[0] + rect[2] and rect[1] <= point[1] <= rect[1] + rect[3]):
            hits = [slot for slot, (x, y, w, h) in self.slots().items()
                    if x <= point[0] <= x + w and y <= point[1] <= y + h]
            if hits:
                name = hits[0]
                self.target.set(name)
        team = name.split()[0]
        if "structural grid" in name:
            rect = list(self.structural_grids.get(team, self.panels[team]))
        else:
            rect = list(self.panels[team] if "panel" in name else self.slots()[name])
        x, y, w, h = rect
        corners = [(x, y), (x + w, y), (x, y + h), (x + w, y + h)]
        corner = next((i for i, p in enumerate(corners)
                       if math.dist(point, p) <= 10 / self.scale), None)
        mode = "draw" if self.redrawing else "resize" if corner is not None else "move" if x <= point[0] <= x + w and y <= point[1] <= y + h else "draw"
        self.remember()
        self.gesture = (name, point, rect, mode, corner, self.snapshot())

    def assign_rectangle(self, name, result, original=None):
        if "panel" in name:
            team = name.split()[0]
            original = original or self.snapshot()
            old_panel = original["panels"][team]
            self.overrides = {
                slot: _panel_rectangle(_relative_rectangle(crop, old_panel), result)
                if slot.startswith(team + "_") else crop
                for slot, crop in original["overrides"].items()
            }
            self.structural_grids[team] = _panel_rectangle(
                _relative_rectangle(original["structural_grids"][team], old_panel), result)
            self.panels[team] = result
        elif "structural grid" in name:
            self.overrides = self.slots()
            self.structural_grids[name.split()[0]] = result
        else:
            # Freeze the other positions before expanding a derived containing panel.
            self.overrides = self.slots()
            self.overrides[name] = result
        if "panel" not in name:
            team = name.split("_")[0] if name in SLOTS else name.split()[0]
            rects = [self.panels[team], self.structural_grids[team],
                     *[r for slot, r in self.slots().items() if slot.startswith(team + "_")]]
            left, top = min(r[0] for r in rects), min(r[1] for r in rects)
            right, bottom = max(r[0] + r[2] for r in rects), max(r[1] + r[3] for r in rects)
            self.panels[team] = [left, top, right - left, bottom - top]
        self.changed()
        self.refresh()

    def drag(self, event):
        if self.gesture is None:
            return
        name, start, rect, mode, corner, original = self.gesture
        px, py = self.source_point(event)
        x, y, w, h = rect
        if mode == "move":
            result = [max(0, min(self.width - w, x + px - start[0])),
                      max(0, min(self.height - h, y + py - start[1])), w, h]
        else:
            opposite = start if mode == "draw" else (x + w if corner in (0, 2) else x,
                                                      y + h if corner in (0, 1) else y)
            result = [min(px, opposite[0]), min(py, opposite[1]),
                      abs(px - opposite[0]), abs(py - opposite[1])]
        if min(result[2:]) < 1:
            return
        self.assign_rectangle(name, result, original)

    def release(self, event):
        if self.gesture:
            name, _, _, mode, _, _ = self.gesture
            if name in SLOTS:
                self.reviewed_slots.add(name)
                if mode == "draw" and self.auto_advance.get():
                    self.next_slot()
        self.gesture = None
        self.redrawing = False
        self.canvas.configure(cursor="")

    def save(self):
        from tkinter import messagebox

        if not messagebox.askyesno("Confirm calibration", "Have you inspected all ten crop previews? "
                                   "Have you drawn both structural grid bands independently? "
                                   "Save these screen positions as a new layout profile?", parent=self.root):
            return
        try:
            save_calibration(self.image_path, self.output_path, self.profiles, self.profile_key,
                             self.panels, {t: v.get() for t, v in self.arrangements.items()},
                             {t: v.get() for t, v in self.directions.items()}, self.overrides, self.layout_name,
                             structural_grids=self.structural_grids, metadata=self.metadata)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("Calibration not saved", str(exc), parent=self.root)
            return
        self.status.set(f"Saved new profile: {self.output_path}. Future frames still require structural revalidation.")


class CalibrationSessionWindow(CalibrationWindow):
    """Switch layouts in one window and save exclusive, resumable profile versions."""

    def __init__(self, root, manifest_path):
        from tkinter import ttk

        self.manifest_path = Path(manifest_path).resolve()
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8-sig"))

        def resolve(value):
            path = Path(value)
            return path if path.is_absolute() else (self.manifest_path.parent / path).resolve()

        self.output_dir = resolve(manifest.get("output_dir", "completed"))
        self.tasks = deepcopy(manifest["tasks"])
        if not self.tasks:
            raise ValueError("Session must contain at least one task")
        profiles = load_calibration_profiles(resolve(manifest["profiles"])) if manifest.get("profiles") else {}
        ids, labels, destinations = set(), set(), set()
        for task in self.tasks:
            for field in ("id", "label", "image", "profile_key", "layout_name"):
                if not isinstance(task.get(field), str) or not task[field].strip():
                    raise ValueError(f"Every task needs {field}")
            if task["id"] in ids or task["label"] in labels:
                raise ValueError("Task ids and labels must be unique")
            destination = (task["profile_key"], task["layout_name"])
            if destination in destinations:
                raise ValueError("Each task must use a unique profile/layout destination")
            ids.add(task["id"])
            labels.add(task["label"])
            destinations.add(destination)
            task["image"] = str(resolve(task["image"]))
            if cv2.imread(task["image"]) is None:
                raise ValueError(f"Unreadable screenshot: {task['image']}")
            if task.get("profiles"):
                imported = load_calibration_profiles(resolve(task["profiles"]))
                profiles[task["profile_key"]] = deepcopy(imported[task["profile_key"]])
        self.completed, self.states = set(), {}
        self.latest_export = None
        checkpoints = sorted(self.output_dir.glob("session-state-*.json")) if self.output_dir.exists() else []
        for checkpoint_path in reversed(checkpoints):
            checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            saved_manifest = checkpoint.get("manifest_path")
            if isinstance(saved_manifest, str) and Path(saved_manifest).resolve() == self.manifest_path:
                self.completed = set(checkpoint["completed"])
                self.states = checkpoint["states"]
                exported = checkpoint.get("profiles_export")
                self.latest_export = Path(exported) if exported else None
                if self.latest_export:
                    profiles = load_calibration_profiles(self.latest_export)
                self.tasks = checkpoint["tasks"]
                break
        self.current_index = 0
        task = self.tasks[0]
        super().__init__(root, task["image"], profiles, task["profile_key"], self.output_dir / "profiles.json", task["layout_name"])
        self.progress = self.tk.StringVar()
        self.task_note = self.tk.StringVar()
        ttk.Label(root, textvariable=self.task_note, wraplength=1400).pack(after=self.session_bar, fill="x", padx=8, pady=2)
        self.task_choice = ttk.Combobox(self.session_bar, values=[t["label"] for t in self.tasks], state="readonly", width=58)
        self.task_choice.pack(side="left")
        self.task_choice.bind("<<ComboboxSelected>>", lambda event: self.switch_task(self.task_choice.current()))
        ttk.Label(self.session_bar, textvariable=self.progress).pack(side="left", padx=12)
        ttk.Button(self.session_bar, text="New layout / screenshot…", command=self.new_task).pack(side="right")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.load_task(0)

    def load_task(self, index):
        self.current_index = index
        task = self.tasks[index]
        self.profile_key, self.layout_name = task["profile_key"], task["layout_name"]
        self.metadata = deepcopy(task.get("metadata", {}))
        profile = self.profiles.get(self.profile_key, {})
        layout = profile.get("layouts", {}).get(self.layout_name, task.get("seed_layout", profile.get("layout", {})))
        self.image_path = Path(task["image"])
        self.frame = cv2.imread(str(self.image_path))
        if self.frame is None:
            raise ValueError(f"Unreadable screenshot: {self.image_path}")
        self.height, self.width = self.frame.shape[:2]
        self.panels = {"blue": [0., self.height * .75, self.width * .4, self.height * .2],
                       "red": [self.width * .6, self.height * .75, self.width * .4, self.height * .2]}
        self.arrangements["blue"].set("horizontal")
        self.arrangements["red"].set("horizontal")
        self.directions["blue"].set("forward")
        self.directions["red"].set("reverse")
        self.overrides, self.structural_grids = {}, {}
        self._load_existing({"layout": layout})
        for team in TEAMS:
            self.structural_grids.setdefault(team, list(self.panels[team]))
        self.reviewed_slots, self.undo_stack = set(), []
        self.initial_state = self.snapshot()
        if task["id"] in self.states:
            self.restore(self.states[task["id"]])
        self.target.set(SLOTS[0])
        self.zoom.set("Fit")
        self.set_zoom()
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)
        self.task_choice.current(index)
        self.progress.set(f"{len(self.completed)}/{len(self.tasks)} layouts confirmed")
        self.task_note.set(" ".join(str(task[key]) for key in ("instructions", "candidate_note") if task.get(key)))
        self.status.set(f"{task['label']} | {self.width}×{self.height} | Review candidate boxes and all ten previews, then confirm geometry.")

    def switch_task(self, index):
        if 0 <= index < len(self.tasks):
            self.states[self.tasks[self.current_index]["id"]] = self.snapshot()
            self.load_task(index)

    def changed(self):
        self.completed.discard(self.tasks[self.current_index]["id"])
        if hasattr(self, "progress"):
            self.progress.set(f"{len(self.completed)}/{len(self.tasks)} layouts confirmed")

    def checkpoint(self):
        self.output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        payload = {"version": 1, "manifest_path": str(self.manifest_path), "tasks": self.tasks,
                   "completed": sorted(self.completed), "states": self.states,
                   "profiles_export": str(self.latest_export.resolve()) if self.latest_export else None}
        with (self.output_dir / f"session-state-{stamp}.json").open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, allow_nan=False)
            stream.write("\n")

    def save(self):
        from tkinter import messagebox
        if not messagebox.askyesno("Confirm layout geometry", "Have you inspected all ten crop previews and the panel/grid boundaries? Confirm this geometry? Hero identity and pick chronology remain unverified.", parent=self.root):
            return
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        output = self.output_dir / f"capture-profiles-{stamp}.json"
        try:
            payload = save_calibration(self.image_path, output, self.profiles, self.profile_key, self.panels,
                                       {t: v.get() for t, v in self.arrangements.items()}, {t: v.get() for t, v in self.directions.items()},
                                       self.overrides, self.layout_name, structural_grids=self.structural_grids,
                                       metadata=self.metadata, replace_layout=True)
            self.profiles, self.latest_export = payload, output
            task = self.tasks[self.current_index]
            self.completed.add(task["id"])
            self.states[task["id"]] = self.snapshot()
            self.checkpoint()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("Calibration not saved", str(exc), parent=self.root)
            return
        pending = [i for i, task in enumerate(self.tasks) if task["id"] not in self.completed]
        self.load_task(pending[0] if pending else self.current_index)
        self.status.set(f"Saved {output}. " + ("Continue with the next layout." if pending else "All geometry tasks saved. Reuse still requires validation."))

    def new_task(self):
        from tkinter import filedialog, messagebox, simpledialog
        filename = filedialog.askopenfilename(parent=self.root, title="Select a local development screenshot", filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp")])
        if not filename:
            return
        label = simpledialog.askstring("New layout", "Tournament and layout name", parent=self.root)
        if not label:
            return
        if label in [task["label"] for task in self.tasks]:
            messagebox.showerror("Name already exists", "Choose a different layout name.", parent=self.root)
            return
        metadata = {}
        for field in ("tournament", "region", "season", "variant"):
            value = simpledialog.askstring("Layout details", field.title(), initialvalue=label if field in ("tournament", "variant") else "", parent=self.root)
            if value is None:
                return
            metadata[field] = value
        if cv2.imread(filename) is None:
            messagebox.showerror("Unreadable screenshot", filename, parent=self.root)
            return
        self.states[self.tasks[self.current_index]["id"]] = self.snapshot()
        slug = "".join(c.lower() if c.isalnum() else "_" for c in label).strip("_") or "layout"
        profile_key = next((task["profile_key"] for task in self.tasks
                            if task.get("metadata", {}).get("tournament") == metadata["tournament"]
                            and task.get("metadata", {}).get("region") == metadata["region"]
                            and task.get("metadata", {}).get("season") == metadata["season"]), slug)
        layout_name = metadata["variant"] or slug
        if (any((task["profile_key"], task["layout_name"]) == (profile_key, layout_name) for task in self.tasks)
                or layout_name in self.profiles.get(profile_key, {}).get("layouts", {})):
            messagebox.showerror("Layout already exists", "This tournament variant already exists. Select its task to edit it, or choose a different variant name.", parent=self.root)
            return
        self.tasks.append({"id": f"{slug}_{len(self.tasks) + 1}", "label": label, "image": str(Path(filename).resolve()),
                           "profile_key": profile_key, "layout_name": layout_name, "metadata": metadata})
        self.task_choice.configure(values=[task["label"] for task in self.tasks])
        self.load_task(len(self.tasks) - 1)

    def close(self):
        from tkinter import messagebox
        self.states[self.tasks[self.current_index]["id"]] = self.snapshot()
        try:
            self.checkpoint()
        except (OSError, ValueError) as exc:
            messagebox.showerror("Progress not saved", str(exc), parent=self.root)
            return
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=Path, help="Prepared multi-layout session JSON")
    parser.add_argument("--image", type=Path)
    parser.add_argument("--profiles", type=Path)
    parser.add_argument("--profile-key")
    parser.add_argument("--layout-name", default="manual_layout")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if not args.session and not all((args.image, args.profile_key, args.output)):
        parser.error("Use --session, or --image with --profile-key and --output")
    if not args.session and args.output.exists():
        parser.error("--output must be a new file; existing profiles are never overwritten")
    if not args.session and args.profiles and args.output.resolve() == args.profiles.resolve():
        parser.error("--output must differ from --profiles")
    profiles = load_calibration_profiles(args.profiles) if args.profiles else {}
    import tkinter as tk

    root = tk.Tk()
    try:
        if args.session:
            CalibrationSessionWindow(root, args.session)
        else:
            CalibrationWindow(root, args.image, profiles, args.profile_key, args.output, args.layout_name)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        from tkinter import messagebox
        messagebox.showerror("Calibration could not open", str(exc), parent=root)
        root.destroy()
        return 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
