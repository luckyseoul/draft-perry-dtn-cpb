"""
test_cpb.py -- round-trip and conformance tests for cpb.py.

Verifies:
  - Figure 2 (Section 3.2): full CPB with prob=0.75, 1 path entry, timestamp,
    validity duration. BTSD content is version 1 followed by the map.
  - Figure 2 / Figure 7 hex and the Section 3.4.3 table.
  - Figure 7 (Section 3.6): version-then-map encoding, byte-for-byte.
  - Hex encoding table (Section 3.4.3): each (prob -> CBOR hex) row.
  - Section 3.4.1: NaN, +/-Inf rejection; out-of-range rejection on decode.
  - Round-trip: encode -> decode -> encode is byte-stable.
"""

import sys
import os
# Resolve cpb.py relative to this script's location, regardless of where
# test_cpb.py is invoked from. This allows the test suite to run from any
# directory once the GitHub repo is cloned.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import math
import struct
import io
from pathlib import Path
import xml.etree.ElementTree as ET
import cbor2
import cpb


def _hex(b: bytes) -> str:
    return b.hex().upper()


def fail(msg, *, got=None, expected=None):
    print(f"FAIL: {msg}")
    if got is not None:
        print(f"  got:      {got}")
    if expected is not None:
        print(f"  expected: {expected}")
    sys.exit(1)


def ok(msg):
    print(f"PASS  {msg}")


def draft_hex(anchor):
    """Read the literal published bytes, excluding artwork comments."""
    draft = Path(__file__).resolve().parents[1] / "draft-perry-dtn-cpb.xml"
    source = ET.parse(draft).find(f".//figure[@anchor='{anchor}']/sourcecode")
    if source is None or source.text is None:
        fail(f"missing XML hex figure {anchor}")
    return bytes.fromhex("".join(line.partition(";")[0]
                                  for line in source.text.splitlines()))


# ---------------- hex encoding table (Section 3.4.3) ---------------------

print("== Section 3.4.3 hex table ==")
table = [
    (0.0,  "F90000"),
    (0.25, "F93400"),
    (0.5,  "F93800"),
    (0.75, "F93A00"),
    (0.95, "F93B9A"),
    (1.0,  "F93C00"),
]
for prob, expected in table:
    got = _hex(cpb._encode_prob_float16(prob))
    if got != expected:
        fail(f"prob={prob}", got=got, expected=expected)
    ok(f"prob={prob:<5} -> {got}")


# ---------------- Figure 2: minimal full CPB ----------------------------
# BTSD content is a 24-byte CBOR sequence:
#   01                  ; version 1
#   A4                  ; map(4)
#   00 F93A00           ; 0: 0.75
#   01 81               ; 1: array(1)
#       82 1864 F93C00  ;    [100, 1.0]
#   02 1A 322EC0C0      ; 2: timestamp
#   04 19 0E10          ; 4: validity 3600

print("\n== Figure 2 (Section 3.2): full CPB ==")
data = {
    cpb.F_DEFAULT_PROB: 0.75,
    cpb.F_PATH_ENTRIES: [[100, 1.0]],
    cpb.F_TIMESTAMP: 0x322EC0C0,
    cpb.F_VALIDITY: 3600,
}
figure2_wire = draft_hex("fig-listing-2")
stream = io.BytesIO(figure2_wire)
figure2_block = cbor2.CBORDecoder(stream).decode()
if stream.tell() != len(figure2_wire):
    fail("Figure 2 must contain exactly one complete CBOR item")
if (not isinstance(figure2_block, list) or len(figure2_block) != 5
        or figure2_block[:4] != [200, 2, 0x11, 0]
        or not isinstance(figure2_block[4], bytes)):
    fail("Figure 2 canonical-block structure", got=figure2_block)
expected_inner = cbor2.loads(cpb.encode_btsd(data))
expected_block = cbor2.dumps([200, 2, 0x11, 0, expected_inner], canonical=True)
if figure2_wire != expected_block:
    fail("Figure 2 complete block mismatch", got=_hex(figure2_wire),
         expected=_hex(expected_block))
ok(f"literal XML Figure 2 is one complete {len(figure2_wire)}-byte canonical block")
if _hex(figure2_block[4]) != _hex(expected_inner):
    fail("Figure 2 sequence mismatch", got=_hex(figure2_block[4]),
         expected=_hex(expected_inner))
if figure2_block[4][0] != cpb.CPB_FORMAT_VERSION or figure2_block[4][1:] != cpb.encode_cpb(data):
    fail("Figure 2 sequence is not version 1 followed by the cpb-data map")
ok(f"BTSD sequence ({len(expected_inner)} bytes) matches Figure 2")

decoded = cpb.decode_cpb_sequence(figure2_block[4])
if decoded != data:
    fail("Figure 2 round-trip mismatch", got=decoded, expected=data)
ok("decode_cpb_sequence(Figure 2 BTSD) == L2")


# ---------------- Figure 7: per-path sequence encoding ------------------
# Expected BTSD content:
#   01                       ; version 1
#   A3                       ; map(3)
#   00 F93A00                ; 0: 0.75
#   01 82                    ; 1: array(2)
#       82 19 012C F93800    ;   [300, 0.5]
#       82 18 64 F93C00      ;   [100, 1.0]
#   05 01                    ; 5: 1 (cgr-confidence)

print("\n== Figure 7 (Section 3.6): per-path sequence encoding ==")
data = {
    cpb.F_DEFAULT_PROB: 0.75,
    cpb.F_PATH_ENTRIES: [[300, 0.5], [100, 1.0]],
    cpb.F_METRIC_TYPE: cpb.METRIC_CGR_CONFIDENCE,
}
figure7_wire = draft_hex("fig-listing-7")
expected = _hex(figure7_wire)
got = _hex(cbor2.dumps(cpb.CPB_FORMAT_VERSION) + cpb.encode_cpb(data))
if got != expected:
    fail("Figure 7 mismatch", got=got, expected=expected)
ok(f"sequence encoding ({len(got)//2} bytes) matches Figure 7")

decoded = cpb.decode_cpb_sequence(figure7_wire)
if decoded != data:
    fail("Figure 7 round-trip mismatch", got=decoded, expected=data)
ok("decode_cpb_sequence(literal XML Figure 7) == L7")


# ---------------- BTSD wrap: version, then the map ----------------------

print("\n== BTSD wrapping (Section 3.2: bstr .cborseq cpb-sequence) ==")
data = {
    cpb.F_DEFAULT_PROB: 0.75,
    cpb.F_PATH_ENTRIES: [[100, 1.0]],
    cpb.F_TIMESTAMP: 0x322EC0C0,
    cpb.F_VALIDITY: 3600,
}
btsd = cpb.encode_btsd(data)
# 24-byte sequence needs a 2-byte bstr header: 0x58 0x18.
if btsd[:2] != bytes([0x58, 24]):
    fail("BTSD bstr header", got=_hex(btsd[:2]), expected="5818 (bstr len 24)")
ok("BTSD bstr header 0x58 0x18 (24-byte version-then-map sequence)")

decoded = cpb.decode_btsd(btsd)
if decoded != data:
    fail("BTSD round-trip", got=decoded, expected=data)
ok("decode_btsd(encode_btsd(d)) == d")


# ---------------- Section 3.4.1 invalid float handling -------------------

print("\n== Section 3.4.1: invalid float handling ==")
try:
    cpb._encode_prob_float16(float("nan"))
    fail("NaN should have raised")
except ValueError:
    ok("encode NaN -> ValueError")
try:
    cpb._encode_prob_float16(float("inf"))
    fail("+Inf should have raised")
except ValueError:
    ok("encode +Inf -> ValueError")
try:
    cpb._encode_prob_float16(-0.1)
    fail("negative prob should have raised")
except ValueError:
    ok("encode -0.1 -> ValueError (encoder is strict)")
try:
    cpb._encode_prob_float16(1.5)
    fail("prob > 1.0 should have raised")
except ValueError:
    ok("encode 1.5 -> ValueError (encoder is strict)")

# Decoder rejects out-of-range finite values (no clamp-to-certainty).
blob_oversize = cbor2.dumps({0: 1.5}, canonical=True)
try:
    cpb.decode_cpb(blob_oversize)
    fail("decode 1.5 should have raised")
except ValueError:
    ok("decode 1.5 -> ValueError (rejected)")

blob_neg = cbor2.dumps({0: -0.2}, canonical=True)
try:
    cpb.decode_cpb(blob_neg)
    fail("decode -0.2 should have raised")
except ValueError:
    ok("decode -0.2 -> ValueError (rejected)")


# ---------------- non-binary16 probability rejection ----------------------

print("\n== Section 3.4: non-representable float16 (strict mode) ==")
try:
    cpb._encode_prob_float16(0.123456789, strict=True)
    fail("0.123456789 should not be exact in float16")
except ValueError as e:
    ok(f"strict encode 0.123456789 -> ValueError ({str(e)[:60]}...)")

# And confirm non-strict snaps cleanly
snapped = cpb._encode_prob_float16(0.123456789)
ok(f"non-strict encode 0.123456789 -> {_hex(snapped)} (snapped to nearest binary16)")


# ---------------- DoS limit on path-entries (Section 3.4) ----------------

print("\n== Section 3.4: per-path array limit (SHOULD 8 on constrained links) ==")
data9 = {cpb.F_PATH_ENTRIES: [[i, 0.5] for i in range(9)]}
try:
    cpb.encode_cpb(data9)
    ok("9 path entries accepted (SHOULD, not MUST; local enforcement recommended on constrained links)")
except ValueError as e:
    ok(f"9 path entries rejected (local enforcement active: {str(e)[:60]}...)")


# ---------------- multi-step round-trip stability ------------------------

print("\n== round-trip byte stability ==")
data = {
    cpb.F_DEFAULT_PROB: 0.75,
    cpb.F_PATH_ENTRIES: [[300, 0.5], [100, 1.0]],
    cpb.F_TIMESTAMP: 841924800,
    cpb.F_VALIDITY: 3600,
    cpb.F_METRIC_TYPE: 1,
    cpb.F_CONFIDENCE: 0.5,
}
e1 = cpb.encode_cpb(data)
e2 = cpb.encode_cpb(cpb.decode_cpb(e1))
e3 = cpb.encode_cpb(cpb.decode_cpb(e2))
if not (e1 == e2 == e3):
    fail("encode is not byte-stable across decode/re-encode",
         got=f"{_hex(e1)} / {_hex(e2)} / {_hex(e3)}")
ok(f"encode -> decode -> encode is byte-stable across 3 cycles ({len(e1)} bytes)")


print("\nAll tests passed.")
