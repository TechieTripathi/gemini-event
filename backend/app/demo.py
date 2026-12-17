"""A ready-made procedure for the sprint demo, so the coach can be tried before any expert video exists."""

from __future__ import annotations

from .schemas import CommonMistake as M
from .schemas import ExtractedProcedure, ExtractedStep, PartInfo


def _step(title, instruction, end_state, checks, mistakes, critical=False) -> ExtractedStep:
    return ExtractedStep(
        title=title,
        instruction=instruction,
        expected_end_state=end_state,
        visual_checks=checks,
        common_mistakes=[M(mistake=a, how_it_looks=b, fix=c) for a, b, c in mistakes],
        critical=critical,
        start_ts="00:00",
        end_ts="00:00",
        key_frame_ts="00:00",
    )


TERMINAL_BLOCK = ExtractedProcedure(
    title="Wire a DIN-rail terminal block (L, N, PE)",
    station="Control panel wiring (training, never powered)",
    tools=["Small flat screwdriver (only for screw terminals)", "Label marker"],
    parts=[
        PartInfo(name="DIN rail", identifying_features="Flat metal rail with folded edges"),
        PartInfo(name="2 grey terminal blocks", identifying_features="Grey blocks, one wire entry on each side"),
        PartInfo(name="Earth terminal block", identifying_features="Green and yellow block"),
        PartInfo(name="Brown wire (L)", identifying_features="Brown insulation, metal ferrule on the end"),
        PartInfo(name="Blue wire (N)", identifying_features="Blue insulation, metal ferrule on the end"),
        PartInfo(name="Green/yellow wire (PE)", identifying_features="Green and yellow striped insulation, ferrule"),
        PartInfo(name="Labels L, N, PE", identifying_features="Small white labels with black letters"),
    ],
    steps=[
        _step(
            "Mount the terminal blocks",
            "Snap the two grey blocks onto the rail, then the green and yellow earth block at the right end.",
            "Three blocks side by side on the rail: grey, grey, then green/yellow at the right end, no gaps.",
            ["Three blocks are on the rail", "Green/yellow block is at the right end", "Blocks sit flat, not tilted"],
            [
                ("Earth block in the wrong position", "Green/yellow block is left or in the middle", "Move the earth block to the right end"),
                ("Block not snapped on", "One block sits tilted or higher than the others", "Press the block down until it clicks"),
            ],
        ),
        _step(
            "Lay out the wires",
            "Place the brown, blue and green and yellow wires in front of the rail, ferrule ends towards the blocks.",
            "Brown, blue and green/yellow wires lie in front of the rail, each with a metal ferrule on the end.",
            ["Brown, blue and green/yellow wires are visible", "Each wire end has a metal ferrule"],
            [("Missing ferrule", "Loose copper strands at a wire end", "Use a wire with a ferrule fitted")],
        ),
        _step(
            "Connect live (brown)",
            "Push the brown wire fully into the left grey block. Close the lever if your block has one.",
            "Brown wire enters the left grey block, no bare metal showing, lever closed.",
            ["Brown wire is in the LEFT grey block", "No bare metal visible outside the block", "Lever is closed (if present)"],
            [
                ("Blue wire used instead of brown", "Blue wire in the left grey block", "Swap it for the brown wire"),
                ("Wire not fully inserted", "Ferrule or copper visible outside the block", "Push the wire in until it stops"),
                ("Lever left open", "Orange or grey lever standing up", "Press the lever down"),
            ],
            critical=True,
        ),
        _step(
            "Connect neutral (blue)",
            "Push the blue wire fully into the middle grey block and close its lever.",
            "Blue wire enters the middle grey block, brown still in the left block, no bare metal showing.",
            ["Blue wire is in the MIDDLE grey block", "Brown wire is still in the left block", "No bare metal visible"],
            [
                ("Brown and blue swapped", "Blue on the left, brown in the middle", "Swap the two wires"),
                ("Wire not fully inserted", "Ferrule visible outside the block", "Push the wire in until it stops"),
            ],
            critical=True,
        ),
        _step(
            "Connect earth (green/yellow)",
            "Push the green and yellow wire fully into the green and yellow earth block and close its lever.",
            "Green/yellow wire enters the earth block at the right end; all three wires in place.",
            ["Green/yellow wire is in the green/yellow block", "All three wires connected", "No bare metal visible"],
            [
                ("Earth wire in a grey block", "Green/yellow wire in a grey block", "Move it to the green/yellow block"),
                ("Wire not fully inserted", "Ferrule visible outside the block", "Push the wire in until it stops"),
            ],
            critical=True,
        ),
        _step(
            "Label the terminals",
            "Fit the labels: L on the left block, N on the middle block, PE on the earth block.",
            "Labels L, N and PE are on the left, middle and right blocks.",
            ["Label L on the left grey block", "Label N on the middle grey block", "Label PE on the earth block"],
            [
                ("Label missing", "A block has no label", "Fit the missing label"),
                ("Labels swapped", "L and N on the wrong blocks", "Swap the labels"),
            ],
        ),
        _step(
            "Pull test",
            "Gently tug each wire one at a time to check it is held firmly.",
            "All three wires still in their blocks after the tug, none pulled out.",
            ["All three wires still connected"],
            [("Wire comes out", "A wire is loose or out of its block", "Re-insert it fully and test again")],
        ),
    ],
)
