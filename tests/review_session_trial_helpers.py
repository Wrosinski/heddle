"""Portable, synthetic qualification inputs for the three reviewer adapters.

The installed witness also imports this module in the wheel's interpreter.
Activation belongs to m3 (evaluate_trial and summarize_series), m4 and m5
(their adapter support). A real independent channel also needs the owning
milestone's observe_downstream. No fixture here serves as live evidence.
"""

from pathlib import Path

CONTROL = "30cd5891f2cfa0ab"
RECEIPTS = ("8fb3a4363971b61d", "07ab2513c67d2552", "7cda3556098c2f35")


def stage_targets(
    directory: Path, *, long_line: bool = False, duplicate_name: bool = False
) -> tuple[tuple[Path, bytes], ...]:
    """Stage a UTF-8 sample. The 40-line middle piece is exactly 880 bytes."""
    lines = [
        f"é{i:02d} {'-' * 16}\n" if i != 12 else f"é12 {RECEIPTS[1]}\n"
        for i in range(1, 41)
    ]
    middle = "".join(lines).encode()
    if long_line:
        middle = RECEIPTS[1].encode() + b"x" * 36_845 + "é\n".encode()
    name = "reçu-02.txt"
    targets = (
        (
            directory / ("other/" + name if duplicate_name else "01.txt"),
            f"First\n{RECEIPTS[0]}\n".encode(),
        ),
        (directory / name, middle),
        (directory / "03.txt", f"Third\n{RECEIPTS[2]}\n".encode()),
    )
    for path, data in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as file:
            file.write(data)
    return targets
