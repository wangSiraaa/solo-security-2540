#!/usr/bin/env python3
"""Drill for the intake + pickup station.

Covers every acceptance point from the task statement:

* a mixed opening pouch is split, by original item number, into a
  quarantined signed proof, ordinary open pages, a pending-disposal item
  that does not block the ordinary item behind it, and a formal item that
  can be restored and re-quarantined;
* an ordinary office page really reaches one authorized clerk; the source
  item's sign-off state is swapped while its name and post are kept; the
  item is then restored and the pickup post removed, with the resulting
  state changes shown;
* another role inspecting its own pigeonhole never sees quarantined
  content;
* the shift has exactly one closed and one open pigeonhole; the
  maintenance worker must receive an unsigned pass form before going on
  post; the inspector may collect a freshly approved proof before close;
  ordinary public forms wait in the open face;
* BOTH delivery routes work:
    route A: pass form via the open face, closed pigeonhole retained;
    route B: closed-pigeonhole appointment, release, then proof delivery;
* edge timing (early inspector / late maintenance worker) is decided and
  demonstrated, including received-but-uncollected closeout.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from prooflib.intake import (Intake, IntakeError, PROOF, ORDINARY, FORMAL,
                             QUARANTINED, PENDING_DISPOSAL, OPEN, RESTORED)
from prooflib.pickup import (PickupStation, PickupError, Role,
                             COLLECTED, WITHDRAWN)

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond)))
    print("  [%s] %s%s" % ("OK" if cond else "FAIL", name,
                           (" -- " + detail) if detail else ""))
    if not cond:
        raise SystemExit("CHECK FAILED: %s %s" % (name, detail))


def section(title):
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


# shift runs from minute 0 to minute 120; roles have their own post hours
SHIFT_OPEN, SHIFT_CLOSE = 0, 120


def build_station():
    station = PickupStation("shift-2540", SHIFT_OPEN, SHIFT_CLOSE)
    station.add_role(Role("clerk", can_recollect=True, faces=("open",)),
                     staffed_from=10, staffed_until=110)
    station.add_role(Role("maintenance", faces=("closed", "open")),
                     staffed_from=20, staffed_until=100)
    station.add_role(Role("inspector", can_recollect=True,
                          faces=("closed", "open")),
                     staffed_from=30, staffed_until=120)
    return station


# ------------------------------------------------------------- 1. the intake
def drill_intake():
    section("1. Mixed pouch: quarantine proofs, print ordinary pages, "
            "isolate the mismatched item, restore a formal item")
    intake = Intake("shift-2540")

    # the pouch: signed proof, blank practice page, a legally delivered item
    # that violates the new binding convention, then a normal office page
    intake.admit("A-01", PROOF, "signed proof sheet (sealed)")
    intake.admit("A-02", ORDINARY, "blank practice page 1")
    intake.admit("A-03", FORMAL, "re-bound item, old convention",
                 conforms=False, reason="binding convention mismatch")
    intake.admit("A-04", ORDINARY, "normal office page")
    intake.admit("A-05", FORMAL, "formal item held pending re-approval")
    intake.quarantine("A-05", "held until re-approval arrives")

    by_no = {s.item_no: s for s in intake.surfaces_for("intake")}
    check("proof A-01 quarantined by its original number",
          by_no["A-01"].state == QUARANTINED)
    check("ordinary A-02 is an open work surface",
          by_no["A-02"].state == OPEN)
    check("mismatched A-03 confirmed as pending disposal on its own",
          by_no["A-03"].state == PENDING_DISPOSAL)
    check("the normal page A-04 behind it still goes out",
          by_no["A-04"].state == OPEN)
    check("formal A-05 held in quarantine for now",
          by_no["A-05"].state == QUARANTINED)

    # another role must not see quarantined / pending content
    clerk_view = {s.item_no: s for s in intake.surfaces_for("clerk")}
    check("clerk cannot see quarantined proof content",
          "A-01" not in clerk_view)
    check("clerk cannot see pending-disposal content",
          "A-03" not in clerk_view)
    check("clerk does see ordinary open surfaces",
          {"A-02", "A-04"} <= set(clerk_view))

    # the formal item is re-approved and put back under the same number
    restored = intake.restore("A-05", "re-approval received")
    check("restored formal item keeps its original number",
          restored.item_no == "A-05" and restored.state == RESTORED)
    check("restored item is now visible to staff",
          any(s.item_no == "A-05" for s in intake.surfaces_for("clerk")))

    # a proof can never be restored into circulation
    try:
        intake.restore("A-01")
        bad = False
    except IntakeError:
        bad = True
    check("a signed proof cannot be restored as an open surface", bad)
    return intake


# ---------------------------------------------- 2. handover, swap, restore
def drill_handover(intake):
    section("2. Real handover to an authorized clerk, then swap the source "
            "sign-off, restore, and remove the pickup post")
    station = build_station()
    surface = intake.surface("A-04")
    title, kind = surface.title, surface.kind

    station.place_open("P-A04", surface, now=15)
    piece = station.collect("P-A04", "clerk", now=20)
    check("normal office page really reaches the authorized clerk",
          piece.state == COLLECTED and piece.collected_by == "clerk")

    # swap the SOURCE item's sign-off state, keeping the same name and post
    intake.quarantine("A-04", "sign-off swapped: withdrawn for re-check")
    swapped = intake.surface("A-04")
    check("source sign-off swapped to quarantined, name and post kept",
          swapped.state == QUARANTINED and swapped.title == title
          and swapped.kind == kind)
    check("collected piece still carries the same item number",
          station.piece("P-A04").item_no == "A-04")
    # the already handed-out piece can be re-collected by an authorized role
    again = station.recollect("P-A04", "clerk", now=25)
    check("authorized clerk can re-collect within the shift",
          again.state == COLLECTED)
    try:
        station.recollect("P-A04", "maintenance", now=25)
        denied = False
    except PickupError:
        denied = True
    check("a role without re-collect rights is refused", denied)

    # restore the source item, then stand down the pickup post
    intake.reopen("A-04", "sign-off restored")
    check("restored source is open again under the same number",
          intake.surface("A-04").state == OPEN
          and intake.surface("A-04").item_no == "A-04")
    entry = station.roles.pop("clerk")
    check("pickup post removed from the station",
          "clerk" not in station.roles and entry["role"].name == "clerk")
    try:
        station.collect("P-A04", "clerk", now=30)
        no_post = False
    except PickupError:
        no_post = True
    check("after the post is removed the clerk can no longer collect",
          no_post)
    return station


# ------------------------------------------- 3. route A: open-face delivery
def drill_route_a(intake):
    section("3. Route A: maintenance pass form in the OPEN face, closed "
            "pigeonhole retained")
    station = build_station()
    pass_surface = intake.admit(
        "B-01", ORDINARY, "unsigned maintenance pass form")
    public_form = intake.admit("B-02", ORDINARY, "public form waiting print")

    # pass form into the open face; the closed pigeonhole stays free
    station.place_open("PASS-A", pass_surface, now=25, anonymous=True,
                       holder="maintenance")
    station.place_open("PUB-A", public_form, now=26)
    check("closed pigeonhole is still free",
          station.who_holds_closed() is None)
    check("public forms queue in the open face without blocking anything",
          [p.piece_id for p in station.open_queue()] == ["PASS-A", "PUB-A"])

    # maintenance worker arrives as appointed and takes the unsigned form
    taken = station.collect("PASS-A", "maintenance", now=30)
    check("on-time maintenance worker gets the unsigned pass form",
          taken.state == COLLECTED and taken.anonymous
          and taken.collected_by == "maintenance")
    check("closed pigeonhole retained throughout route A",
          station.who_holds_closed() is None)

    # closed-slot privacy: the inspector cannot see open-bound content that
    # is not theirs beyond the public queue, and no closed content exists
    check("inspector sees only open-queue pieces (no closed content)",
          {p.piece_id for p in station.visible_pieces("inspector")}
          == {"PUB-A"})
    return station


# ----------------------------- 4. route B: closed appointment then release
def drill_route_b(intake):
    section("4. Route B: closed-pigeonhole appointment, release, then proof")
    station = build_station()
    pass_surface = intake.admit(
        "C-01", ORDINARY, "unsigned maintenance pass form (appointment)")
    # the proof gets approved during the shift and is restored
    proof = intake.admit("C-02", FORMAL, "freshly approved proof")
    intake.quarantine("C-02", "awaiting the late approval")
    public_form = intake.admit("C-03", ORDINARY, "public form waiting print")
    station.place_open("PUB-B", public_form, now=15)

    # reserve the single closed pigeonhole for the maintenance appointment
    station.reserve_closed("PASS-B", pass_surface, now=20,
                           appointment_for="maintenance", anonymous=True)
    check("closed pigeonhole now occupied for maintenance",
          station.who_holds_closed() == "maintenance")

    # an early inspector cannot take it and cannot even see its content
    check("early inspector does not see the closed content",
          station.closed_disclosed_to("inspector") is None)
    try:
        station.collect("PASS-B", "inspector", now=35)
        blocked = False
    except PickupError:
        blocked = True
    check("inspector cannot collect a closed piece bound to maintenance",
          blocked)
    check("the public waiting form does not block closed-slot work",
          station.piece("PUB-B").face == "open"
          and station.who_holds_closed() == "maintenance")

    # maintenance arrives as appointed: gets the form and frees the slot
    taken = station.collect("PASS-B", "maintenance", now=40)
    check("on-time maintenance worker gets the appointment form",
          taken.state == COLLECTED and taken.anonymous)
    check("collection debits (frees) the closed pigeonhole",
          station.who_holds_closed() is None)

    # the proof is approved mid-shift, restored, and handed to the inspector
    intake.restore("C-02", "approval completed at minute 45")
    station.place_closed("PROOF-B", intake.surface("C-02"), now=50,
                         holder="inspector")
    proof_piece = station.collect("PROOF-B", "inspector", now=55)
    check("inspector collects the freshly approved proof before close",
          proof_piece.state == COLLECTED
          and proof_piece.collected_by == "inspector")
    return station


# ------------------------------ 5. timing edge cases and shift close-out
def drill_edge_cases(intake):
    section("5. Early inspector / late maintenance worker, and "
            "received-but-uncollected close-out")
    station = build_station()
    pass_surface = intake.admit(
        "D-01", ORDINARY, "unsigned maintenance pass form (late worker)")

    # inspector is post-staffed only from minute 30; the closed slot is
    # reserved for maintenance, so an early inspector simply finds it held
    station.reserve_closed("PASS-D", pass_surface, now=20,
                           appointment_for="maintenance", anonymous=True)
    check("before the inspector's post opens, maintenance holds the slot",
          station.who_holds_closed() == "maintenance")

    # maintenance post closes at 100; the worker never shows.  The station
    # releases the appointment and withdraws the uncollected form
    try:
        station.collect("PASS-D", "maintenance", now=105)
        late = False
    except PickupError:
        late = True
    check("a maintenance worker arriving after post hours cannot collect",
          late)
    released = station.release_closed("PASS-D", now=105,
                                      note="no-show: appointment released")
    check("releasing the no-show frees the closed pigeonhole",
          released.state == WITHDRAWN
          and station.who_holds_closed() is None)

    # a received-but-uncollected open piece survives to the close-out record
    left = intake.admit("D-02", ORDINARY, "public form left uncollected")
    station.place_open("PUB-D", left, now=60)
    closeout = station.close(now=SHIFT_CLOSE)
    check("received-but-uncollected pieces stay on record at close",
          [p["piece_id"] for p in closeout["uncollected"]] == ["PUB-D"])
    check("withdrawn appointment is not listed as uncollected",
          all(p["piece_id"] != "PASS-D" for p in closeout["uncollected"]))

    # nothing can move once the shift is closed
    try:
        station.place_open("X", left, now=121)
        shut = False
    except PickupError:
        shut = True
    check("the station rejects deliveries after close", shut)
    return station


def main():
    intake = drill_intake()
    drill_handover(intake)
    drill_route_a(intake)
    drill_route_b(intake)
    drill_edge_cases(intake)

    section("SUMMARY")
    for name, ok in CHECKS:
        print("  [%s] %s" % ("OK" if ok else "FAIL", name))
    print("\nall %d intake/pickup checks passed" % len(CHECKS))


if __name__ == "__main__":
    main()
