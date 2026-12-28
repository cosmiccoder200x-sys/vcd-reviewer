"""Compare sequential and checkpointed repeated time-window parsing.

Run from the repository root:
    python benchmarks/benchmark_index.py --timestamps 500000 --queries 5
"""
import argparse
import tempfile
import time
from pathlib import Path

from vcdreviewer.parser import read_vcd
from vcdreviewer.timing import TimingOptions


def generate(path, timestamps):
    with path.open("w", encoding="ascii") as stream:
        stream.write("""$timescale 1ns $end
$scope module tb $end
$var wire 1 ! clk $end
$var wire 16 b data $end
$upscope $end
$enddefinitions $end
""")
        for tick in range(timestamps):
            stream.write(f"#{tick * 2}\n{tick & 1}!\nb{tick & 65535:016b} b\n")


def timed(call, repeats):
    started = time.perf_counter()
    for _ in range(repeats):
        call()
    return time.perf_counter() - started


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timestamps", type=int, default=100_000)
    parser.add_argument("--queries", type=int, default=3)
    args = parser.parse_args()
    if args.timestamps < 2 or args.queries < 1:
        parser.error("timestamps must be >= 2 and queries must be >= 1")

    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "large.vcd"
        sidecar = Path(str(source) + ".vcdidx")
        generate(source, args.timestamps)
        starts = [int(args.timestamps * (i + 1) / (args.queries + 1)) * 2
                  for i in range(args.queries)]

        # First run creates the sidecar. Time only subsequent indexed queries.
        read_vcd(source, timing=TimingOptions(start=starts[0]),
                 index_path=sidecar)
        def indexed():
            for start in starts:
                read_vcd(source, timing=TimingOptions(start=start),
                         index_path=sidecar)

        def sequential():
            for start in starts:
                read_vcd(source, timing=TimingOptions(start=start),
                         index_path=Path(directory) / "no-index")

        indexed_seconds = timed(indexed, 1)
        sequential_seconds = timed(sequential, 1)
        print(f"timestamps: {args.timestamps}")
        print(f"queries: {args.queries}")
        print(f"indexed seconds: {indexed_seconds:.3f}")
        print(f"sequential seconds: {sequential_seconds:.3f}")
        if indexed_seconds:
            print(f"speedup: {sequential_seconds / indexed_seconds:.2f}x")


if __name__ == "__main__":
    main()
