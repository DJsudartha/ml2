import pytest

from backend.scripts.capture_complete_drafts import CaptureRuntime


def test_capture_runtime_accumulates_stages_and_reports_sampled_memory():
    clock = iter((1.0, 1.025, 2.0, 2.01))
    readings = iter(((100, 200), (120, 160), (90, 180)))
    runtime = CaptureRuntime(clock=lambda: next(clock), memory_reader=lambda: next(readings))

    with runtime.stage("crop_extraction_ms"):
        pass
    with pytest.raises(ValueError), runtime.stage("crop_extraction_ms"):
        raise ValueError("measured failure")

    assert runtime.timings["crop_extraction_ms"] == pytest.approx(35.0)
    assert runtime.memory == {
        "metric": "sampled_rss_bytes",
        "sample_count": 3,
        "process_rss_start": 100,
        "process_rss_end": 90,
        "process_rss_peak_sampled": 120,
        "process_tree_rss_peak_sampled": 200,
    }


def test_capture_runtime_reports_unavailable_memory_without_failing_capture():
    runtime = CaptureRuntime(memory_reader=lambda: None)
    runtime.sample_memory()
    assert runtime.memory == {"metric": "sampled_rss_bytes", "sample_count": 0}
