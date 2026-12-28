# Checking a waveform against a rule

The handshake signals in [protocol.vcd](../examples/protocol.vcd) illustrate different
failures. The producer changes data while stalled and a request goes unanswered.
The ordinary report gives a 100 MHz clock and zero warnings. Try these checks
from the repository root with a shell that supports single quotes.

```sh
python3 vcd-reviewer.py -l examples/protocol.vcd \
  --assert '(valid && !ready) |=> (valid && $stable(data))' \
  --assert 'req |-> ##[1:2] ack' --fail-on-violation
```

The first failure is at tick 25 (cycle 3). The previous sample had data
`0xAA` and the current sample has `0xF0`. The second rule first misses its
deadline at tick 35 (cycle 4). The file has a timescale of 1 ns per tick.

**Every true sample triggers a check.** Here `req` stays high at ticks 15
and 25. Both requests miss their deadlines. Use `$rose(req)` to trigger only
on the low-to-high transition, as in [rules.json](../examples/rules.json).

## Inputs

```sh
python3 vcd-reviewer.py -l examples/protocol.vcd --rules examples/rules.json -f json -o report.json
python3 vcd-reviewer.py -l examples/protocol.vcd --protocol valid-ready \
  --bind valid=tb.valid,ready=tb.ready,data=tb.data --protocol req-ack
```

Repeat or combine the three inputs. The two presets expand to the inline
checks above. Use `--bind alias=signal,...` to map names. A rules file holds a
JSON array or an object with a `rules` array. Each rule specifies an `assert`
expression or a `protocol` preset. Optional fields are `name`, `bindings`,
`clock`, `edge` (posedge or negedge), `reset`, `reset_active` (high or low)
and `severity` (info, warning or error). Per-rule settings override CLI defaults.

## When is a rule sampled?

- A plain expression or `always expr` is checked once per settled timestamp.
  Repeated blocks at the same timestamp form one sample.
- Implications, history helpers and rules with an explicit JSON clock or
  edge are clocked. Use a per-rule clock, `-c NAME`, or a one-bit `clk` or
  `clock`. By default the final level must change from 0 to 1. A clock's
  initial value is never an edge. A data update after the clock at the same
  timestamp is visible at that edge.
- `a |-> b` starts on the triggering sample. `a |=> b` starts one cycle
  later. Insert `##N` or `##[m:n]` before `b` for an additional delay.
  Bounds are inclusive. Each trigger passes at the first eligible true
  sample. One match can satisfy multiple overlapping triggers.
- `--reset rst_n --reset-active low` cancels pending obligations and clears
  history even between edges. Active high is the default. Evaluation numbers
  count unsuppressed samples starting at 1.
- `--from` and `--to` limit checks to the inclusive window. Earlier levels
  establish the initial clock level, without creating obligations or history.
  At the window end or EOF each unanswered obligation fails as incomplete.

## Expression subset

Use hierarchical names or unique short names, a bit (`data[0]`) or slice
(`data[7:4]`). Digital vectors are unsigned. Use decimal integers,
`0xFF`, `8'hAA`, `4'b1010` or `4'd7`. Operands are zero-extended for
comparisons and bitwise operations. Use parentheses to make precedence clear.

- Logical `!`, `&&`, `||`, bitwise `&`, `|`, `^`, and comparisons
  `==`, `!=`, `<`, `<=`, `>`, `>=` support four-state values.
  Ordinary comparisons with X/Z yield unknown. Only a definite true value
  triggers a rule or satisfies its consequent. Use `===` or `!==` to compare
  X/Z exactly, or `$isunknown(expr)` to detect them.
- `$onehot(expr)` requires one set bit. `$onehot0(expr)` also accepts zero.
  Both return unknown if any bit is unknown.
- `$past(sig, n)` reads a previous sample (default depth 1), returning X
  when unavailable. `$rose(sig)` and `$fell(sig)` require a known edge on
  the low bit. `$stable(sig)` compares the complete four-state value. These
  three predicates return false without a previous sample.
- The parser accepts up to 256 tokens per expression and bounds delays
  and history depths at 65,536 cycles. Storage depends on these bounds and
  referenced widths. The engine does not retain the full trace.

## Reports and CI

Text includes counts and the first failing sample. JSON adds an `assertions`
array. CSV adds `row_type` to distinguish signal and assertion rows and
encodes the failure snapshot as JSON. Times are absolute VCD ticks.
A never-triggered implication is marked vacuous. Checks cancelled by reset
are reported separately. Severity is descriptive. With `--fail-on-violation`,
a failure at any severity returns status 1 after the report is written.
Without it, violations are informational. Parser error handling still applies.
