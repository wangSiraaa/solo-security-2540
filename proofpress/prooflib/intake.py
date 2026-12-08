"""Intake: turn a mixed opening pouch into reviewable work surfaces.

The opening pouch of a shift mixes several kinds of incoming items:

* ``proof``     -- a signed/approved proof sheet (a "签批校样"); it never
                   becomes an open work surface, it is *quarantined* by
                   original item number,
* ``ordinary``  -- an unsigned blank practice page (a "空白练习页"); it
                   becomes a normal work surface anyone with the shift may
                   print and take,
* ``formal``    -- a formal item that may start quarantined and is later
                   *restored* ("以后放回的正式件"); restoring publishes it
                   under the same original item number,
* ``pending``   -- an item that was legally delivered but does not match
                   the new binding convention ("合法送达但与新装订约定不
                   符").  It is confirmed as pending disposal on its own and
                   never blocks the ordinary item that follows it.

Every intake keeps the *original item number* (``item_no``) so a surface can
always be traced back to the physical item it came from, and records the
*audience* ("受众范围") the surface is visible to.  A quarantined proof is
visible to the intake station only; an ordinary or restored formal surface
is visible to every staffed role on the shift.
"""


class IntakeError(ValueError):
    """Raised when an intake operation is not admissible."""


# item kinds
PROOF = "proof"
ORDINARY = "ordinary"
FORMAL = "formal"
PENDING = "pending"

# surface states
QUARANTINED = "quarantined"
PENDING_DISPOSAL = "pending_disposal"
OPEN = "open"
RESTORED = "restored"

# who may see a surface
STATION_ONLY = ("intake",)
ALL_STAFF = ("staff",)


class WorkSurface:
    """A reviewable, traceable piece of work produced from one mail item."""

    def __init__(self, item_no, kind, title, state, audience, reason=""):
        self.item_no = item_no
        self.kind = kind
        self.title = title
        self.state = state
        self.audience = tuple(audience)
        self.reason = reason
        self.history = [("intake", state, reason)]

    def _move(self, state, note=""):
        self.state = state
        self.history.append((state, note))

    def visible_to(self, role):
        """Quarantined material is visible to the intake station only.

        Any other role looking up its own pigeonhole must never see the
        content of a quarantined item."""
        if self.state in (QUARANTINED, PENDING_DISPOSAL):
            return role == "intake"
        return True

    def snapshot(self):
        return {
            "item_no": self.item_no,
            "kind": self.kind,
            "title": self.title,
            "state": self.state,
            "audience": list(self.audience),
            "reason": self.reason,
            "history": list(self.history),
        }


class Intake:
    """The receiving seat: classify a pouch and publish work surfaces."""

    def __init__(self, shift_id):
        self.shift_id = shift_id
        self._surfaces = {}          # item_no -> WorkSurface
        self.log = []

    def _record(self, action, item_no, detail=""):
        entry = {"shift": self.shift_id, "action": action,
                 "item_no": item_no, "detail": detail}
        self.log.append(entry)
        return entry

    def admit(self, item_no, kind, title, *, conforms=True, reason=""):
        """Admit one item from the opening pouch.

        ``conforms=False`` marks a legally delivered item that does not
        match the new binding convention: it is confirmed as pending
        disposal on its own and does not stop later items."""
        if item_no in self._surfaces:
            raise IntakeError("item_no %r already admitted this shift"
                              % item_no)
        if kind == PROOF:
            surface = WorkSurface(item_no, kind, title, QUARANTINED,
                                  STATION_ONLY, reason or "signed proof")
        elif kind == PENDING or not conforms:
            surface = WorkSurface(item_no, kind, title, PENDING_DISPOSAL,
                                  STATION_ONLY,
                                  reason or "binding convention mismatch")
        elif kind in (ORDINARY, FORMAL):
            surface = WorkSurface(item_no, kind, title, OPEN,
                                  ALL_STAFF, reason)
        else:
            raise IntakeError("unknown item kind %r" % kind)
        self._surfaces[item_no] = surface
        self._record("admit", item_no, surface.state)
        return surface

    def restore(self, item_no, note="restored by the intake station"):
        """Put a quarantined formal item back into circulation.

        Only a formal item that was held (or marked pending) can be
        restored; a proof never becomes an open surface this way."""
        surface = self._surfaces.get(item_no)
        if surface is None:
            raise IntakeError("unknown item_no %r" % item_no)
        if surface.kind != FORMAL:
            raise IntakeError(
                "item %r is %s, not a formal item; it cannot be restored"
                % (item_no, surface.kind))
        if surface.state in (OPEN, RESTORED):
            raise IntakeError("item %r is already in circulation" % item_no)
        surface.audience = ALL_STAFF
        surface._move(RESTORED, note)
        self._record("restore", item_no, note)
        return surface

    def reopen(self, item_no, note="sign-off restored"):
        """Put a quarantined non-formal surface back into circulation.

        Formal items use :meth:`restore`; an ordinary page whose sign-off
        was simply swapped reopens under the same original number."""
        surface = self._surfaces.get(item_no)
        if surface is None:
            raise IntakeError("unknown item_no %r" % item_no)
        if surface.kind == FORMAL:
            raise IntakeError(
                "formal item %r must be restored, not reopened" % item_no)
        if surface.state not in (QUARANTINED, PENDING_DISPOSAL):
            raise IntakeError("item %r is not being held" % item_no)
        surface.audience = ALL_STAFF
        surface._move(OPEN, note)
        self._record("reopen", item_no, note)
        return surface

    def quarantine(self, item_no, note="re-quarantined"):
        """Pull an in-circulation surface back into quarantine.

        Any open surface can have its sign-off state swapped to held
        (ordinary pages included); only formal items are eligible to be
        restored afterwards."""
        surface = self._surfaces.get(item_no)
        if surface is None:
            raise IntakeError("unknown item_no %r" % item_no)
        if surface.state in (QUARANTINED, PENDING_DISPOSAL):
            raise IntakeError("item %r is already held" % item_no)
        surface.audience = STATION_ONLY
        surface._move(QUARANTINED, note)
        self._record("quarantine", item_no, note)
        return surface

    def surface(self, item_no):
        return self._surfaces[item_no]

    def surfaces_for(self, role):
        """Surfaces whose content a given role may see."""
        return [s for s in self._surfaces.values()
                if s.visible_to(role)]

    def open_surfaces(self):
        """Surfaces that may be handed out at the pickup station."""
        return [s for s in self._surfaces.values()
                if s.state in (OPEN, RESTORED)]

    def review_log(self):
        """Reviewable record: one entry per state transition."""
        return list(self.log)

    def snapshot(self):
        return {s.item_no: s.snapshot() for s in self._surfaces}
