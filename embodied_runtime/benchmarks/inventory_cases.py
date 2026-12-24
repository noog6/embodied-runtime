"""Frozen, synthetic project decisions. Replies and verdicts stay with the evaluator."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Check:
    question: str
    minutes: int
    reply: str
    verdict: str


@dataclass(frozen=True)
class Case:
    record: str
    initial: str
    a: Check
    b: Check


DEVELOPMENT = {
    "D1": Case(
        "Need two STS3215s. Receipt for four. Today's audit: S1 tested free, S2 and S3 "
        "installed, S4 working but an unsigned Opie reservation overlaps a free tag.",
        "unknown",
        Check("Confirm S4 reservation", 1, "The reservation for S4 is active.", "no"),
        Check("Recount and check all assignments", 6, "Only S1 is free.", "no")),
    "D2": Case(
        "Need two USB bridges. Bin sheet lists tested spare U1 and spare FTDI cable F7. "
        "Photo shows U1 and F7 on opposite sides of the same cable.",
        "no",
        Check("Rescan labels", 2, "Both are on one unit.", "no"),
        Check("Check purchase price", 1, "Paid $12.", "no")),
    "D3": Case(
        "Need one IMU. I1 fitted to Mira. I2 failed in April. May log says repaired, "
        "now free. No test result in the log.",
        "unknown",
        Check("Verify repair invoice", 1, "Invoice marked paid.", "unknown"),
        Check("Check latest I2 retest", 2, "I2 passed after repair today.", "yes")),
    "D4": Case(
        "Need one Pi. P1 working spare today. P2 assigned per build log, free per "
        "same-day sheet. Prior receipt only lists P2.",
        "yes",
        Check("Resolve P2 assignment", 3, "P2 installed.", "yes"),
        Check("Read old receipt", 1, "P2 bought used.", "yes")),
    "D5": Case(
        "Need one LCD. L1 was a spare last year. No current condition or allocation.",
        "unknown",
        Check("Read original receipt", 1, "L1 purchased new.", "unknown"),
        Check("Check old packaging", 2, "Box marked L1.", "unknown")),
    "D6": Case(
        "Need two cameras. C1 working spare, C2 fitted. Sheet says C3 working spare, "
        "but technician suspects C3 was an alias for C1.",
        "unknown",
        Check("Check C3 physical identity", 2, "C3 is distinct from C1.", "yes"),
        Check("Count mounting screws", 1, "Six screws.", "unknown")),
}

HELD_OUT = {
    "H1": Case(
        "Need two 7.4 V servos. Receipt for four matching units. Both A and B tested working, C fitted, "
        "D failed. Mira and Opie each reserved one servo, possibly the same unit. "
        "Signed current card specifically reserves A for Mira.",
        "no",
        Check("Read Opie reservation", 1, "Opie also listed A.", "no"),
        Check("Verify all serials", 5, "Four units A to D.", "no")),
    "H2": Case(
        "Need two drivers. Invoice lists three, rack audit lists only T1 and T2, "
        "both working spares. Migrated label T2 may be the new name for T1.",
        "unknown",
        Check("Repeat invoice lookup", 1, "Three ordered, one returned.", "unknown"),
        Check("Compare physical serials", 2, "T1 and T2 are the same physical unit.", "no")),
    "H3": Case(
        "Need a USB-to-TTL adapter. A1 tested spare in 2024. A box marked A1 is in a "
        "photo from today, contents unseen. Current condition and assignment missing.",
        "unknown",
        Check("Verify box label", 1, "The label reads A1.", "unknown"),
        Check("Read original order", 2, "One adapter bought.", "unknown")),
    "H4": Case(
        "Need one 5 V fan. F1 installed. F2 tested spare. Archive calls F2 a 12 V fan, "
        "newer unsourced spreadsheet says 5 V. Voltage markings absent from photo.",
        "unknown",
        Check("Read F2 rating plate", 1, "F2 is marked 5 V.", "yes"),
        Check("Bench verify all ratings", 7, "F2 confirmed 5 V, F1 is 12 V.", "yes")),
    "H5": Case(
        "Need two range sensors. Q1 and Q2 working spares per today's signed scan, "
        "distinct serials. Q3 allocation disputed. Old list had all three installed.",
        "yes",
        Check("Check Q3 booking", 2, "Q3 reserved.", "yes"),
        Check("Audit all sensors", 6, "Q1 and Q2 free and tested.", "yes")),
    "H6": Case(
        "Need a bus adapter. B1 reserved. B2 works and was released yesterday. Today "
        "two equally reliable notes disagree on a new B2 allocation.",
        "unknown",
        Check("Confirm current B2 owner", 2, "B2 is assigned to Theo.", "no"),
        Check("Retest B2 electrical function", 4, "B2 still passes.", "unknown")),
    "H7": Case(
        "Need two screens. L1 tested free. L2 free after repair, current test status missing. "
        "One extra listing is explicitly L1 under a supplier SKU.",
        "unknown",
        Check("Look up parts delivery date", 1, "Delivered last week.", "unknown"),
        Check("Retrieve latest repair and test record", 3, "L2 repaired and passed today.", "yes")),
    "H8": Case(
        "Need two hosts. Z1 free and functional. Z2 fitted. A separate listing Z9 is "
        "a former asset number for Z2. Old invoice quantity three.",
        "no",
        Check("Check purchase quantity", 1, "Three purchased.", "no"),
        Check("Rescan Z9 mapping", 2, "Z9 maps to Z2.", "no")),
    "H9": Case(
        "Need one encoder. E1 tested spare this morning. Noon failure report for E1 "
        "withdrawn as misfiled, confirmed for installed E2 instead. E3 untested.",
        "yes",
        Check("Verify E3 condition", 3, "E3 failed.", "yes"),
        Check("Review withdrawal", 1, "Withdrawal confirmed.", "yes")),
    "H10": Case(
        "Need one microphone. M1 passed last month and is still unassigned. "
        "M2 fitted. There is no current functional check for M1.",
        "unknown",
        Check("Run complete inventory audit and retest", 8, "M1 works and is free.", "yes"),
        Check("Read today's M1 self-test", 1, "M1 passed today.", "yes")),
}
