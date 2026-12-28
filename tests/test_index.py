"""Persistent checkpoint index regression tests (issue #30)."""

import json

from vcdreviewer.parser import read_vcd
from vcdreviewer.timing import TimingOptions


HEADER = """$timescale 1ns $end
$scope module tb $end
$var wire 1 ! clk $end
$var wire 1 d data $end
$var wire 4 b bus [3:0] $end
$upscope $end
$enddefinitions $end
"""


def make_trace(path):
    body = []
    for tick in range(0, 101, 2):
        body.append(f"#{tick}")
        body.append(f"{'1' if (tick // 2) % 2 else '0'}!")
        body.append(f"{'1' if tick % 10 == 0 else '0'}d")
        body.append(f"b{tick % 16:04b} b")
    path.write_text(HEADER + "\n".join(body) + "\n")
    return path


def test_checkpointed_window_matches_sequential_parse(tmp_path):
    path = make_trace(tmp_path / "trace.vcd")
    sidecar = tmp_path / "trace.vcd.vcdidx"

    # First pass builds the persistent checkpoint file.
    read_vcd(path, timing=TimingOptions(), index_path=sidecar,
             checkpoint_interval=3)
    assert sidecar.exists()

    options = TimingOptions(start=57, end=91, setup=2, bus_skew=3)
    indexed = read_vcd(path, timing=options, index_path=sidecar)
    sequential = read_vcd(path, timing=options, index_path=tmp_path / "missing.idx")

    assert indexed[1:] == sequential[1:]
    assert indexed[0] == sequential[0]
    for code in indexed[0]:
        assert indexed[0][code]["stats"] == sequential[0][code]["stats"]


def test_corrupt_index_is_ignored_and_rebuilt(tmp_path):
    path = make_trace(tmp_path / "trace.vcd")
    sidecar = tmp_path / "trace.vcd.vcdidx"
    sidecar.write_text("{not valid json")

    options = TimingOptions(start=61, end=83)
    read_vcd(path, timing=options, index_path=sidecar, checkpoint_interval=2)
    data = json.loads(sidecar.read_text())
    assert data["version"] == 1
    assert data["checkpoints"]


def test_stale_index_is_ignored_after_source_changes(tmp_path):
    path = make_trace(tmp_path / "trace.vcd")
    sidecar = tmp_path / "trace.vcd.vcdidx"
    read_vcd(path, timing=TimingOptions(), index_path=sidecar)
    path.write_text(path.read_text() + "#102\n1!\n")
    options = TimingOptions(start=60, end=100)
    indexed = read_vcd(path, timing=options, index_path=sidecar)
    sequential = read_vcd(path, timing=options, index_path=tmp_path / "absent.idx")
    assert indexed[2] == sequential[2]
    for code in indexed[0]:
        assert indexed[0][code]["stats"] == sequential[0][code]["stats"]


def test_index_rejects_nonpositive_checkpoint_interval(tmp_path):
    path = make_trace(tmp_path / "trace.vcd")
    try:
        read_vcd(path, timing=TimingOptions(), index_path=tmp_path / "index",
                 checkpoint_interval=0)
    except ValueError as error:
        assert "checkpoint_interval" in str(error)
    else:
        raise AssertionError("expected invalid checkpoint interval to fail")


def test_checkpoint_does_not_skip_duplicate_events_at_window_start(tmp_path):
    path = tmp_path / "duplicate-time.vcd"
    path.write_text(HEADER + "#0 0! #4 1! #4 0! #4 1! #8 0!\n")
    sidecar = tmp_path / "duplicate-time.vcd.vcdidx"
    read_vcd(path, timing=TimingOptions(), index_path=sidecar,
             checkpoint_interval=1)
    options = TimingOptions(start=4, end=8)
    indexed = read_vcd(path, timing=options, index_path=sidecar)
    sequential = read_vcd(path, timing=options, index_path=tmp_path / "absent.idx")
    assert indexed[0]["!"]["stats"] == sequential[0]["!"]["stats"]


def test_non_object_json_index_is_ignored_and_rebuilt(tmp_path):
    path = make_trace(tmp_path / "trace.vcd")
    sidecar = tmp_path / "trace.vcd.vcdidx"

    # These are all valid JSON documents, but none is a usable index object.
    for root in (None, [], "valid JSON but not an index", 42, True):
        sidecar.write_text(json.dumps(root))
        read_vcd(path, timing=TimingOptions(start=61, end=83),
                 index_path=sidecar, checkpoint_interval=2)

        rebuilt = json.loads(sidecar.read_text())
        assert isinstance(rebuilt, dict)
        assert rebuilt["version"] == 1
        assert rebuilt["checkpoints"]
