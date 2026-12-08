"""Pickup station: real pigeonholes, staff roles and shift hours.

The station owns exactly two physical pigeonholes per shift:

* one **closed pigeonhole** ("密闭格") -- holds at most one piece, visible
  only to the role it is reserved for; it can hold an appointment
  ("约领"),
* one **open pigeonhole** ("公开格") -- visible to every active role, may
  queue several pieces behind one another.

It is the station itself that performs every handover and every slot
debit/credit ("由站点自己执行交件和扣位"); callers never mutate a slot.
Rules enforced here:

* a piece can only be placed while the shift is open,
* a role can only collect while its own post is staffed and the shift is
  open,
* the closed pigeonhole is single-occupancy and appointment-bound; the
  open pigeonhole never blocks a closed-slot delivery and vice versa,
* a collected piece can be re-collected only by an authorized role and
  only while the shift is still open,
* the station can withdraw a piece from either face; a withdrawn
  appointment frees the closed pigeonhole for the next piece.

Uncollected received pieces ("已收未领") stay on record at close of shift
and can be reviewed or disposed of afterwards.
"""

from .intake import IntakeError

CLOSED = "closed"
OPEN = "open"

WAITING = "waiting"        # held in a pigeonhole, not yet collected
COLLECTED = "collected"    # handed to a role
WITHDRAWN = "withdrawn"    # pulled back by the station


class PickupError(ValueError):
    """Raised when a pickup operation is not admissible."""


class Role:
    """A staffed post with the pickup faces it is entitled to use."""

    def __init__(self, name, *, can_recollect=False, faces=(OPEN,)):
        self.name = name
        self.can_recollect = can_recollect
        self.faces = tuple(faces)

    def may_use(self, face):
        return face in self.faces


class Piece:
    """One physical piece routed from an intake work surface to a face."""

    def __init__(self, piece_id, surface, face, *, holder=None,
                 appointment_for=None, anonymous=False):
        self.piece_id = piece_id
        self.item_no = surface.item_no
        self.title = surface.title
        self.face = face
        self.holder = holder                    # role name while waiting
        self.appointment_for = appointment_for  # role bound to an appointment
        self.anonymous = anonymous              # unsigned pass form
        self.state = WAITING
        self.collected_by = None
        self.history = [("placed", face, holder or appointment_for or "")]

    def snapshot(self):
        return {
            "piece_id": self.piece_id,
            "item_no": self.item_no,
            "title": self.title,
            "face": self.face,
            "holder": self.holder,
            "appointment_for": self.appointment_for,
            "anonymous": self.anonymous,
            "state": self.state,
            "collected_by": self.collected_by,
            "history": list(self.history),
        }


class PickupStation:
    def __init__(self, shift_id, open_from, open_until):
        self.shift_id = shift_id
        self.open_from = open_from      # inclusive clock minute
        self.open_until = open_until    # exclusive clock minute
        self.roles = {}
        self._closed = None             # single Piece or None
        self._open = []                 # queue of Pieces
        self._pieces = {}               # piece_id -> Piece
        self.log = []

    # ---------------------------------------------------------- provisioning
    def add_role(self, role, *, staffed_from=None, staffed_until=None):
        self.roles[role.name] = {
            "role": role,
            "staffed_from": self.open_from if staffed_from is None
            else staffed_from,
            "staffed_until": self.open_until if staffed_until is None
            else staffed_until,
        }
        return role

    def _record(self, action, piece_id, detail=""):
        self.log.append({"shift": self.shift_id, "action": action,
                         "piece_id": piece_id, "detail": detail})

    def _shift_open(self, now):
        return self.open_from <= now < self.open_until

    def _role_active(self, role_name, now):
        entry = self.roles.get(role_name)
        if entry is None:
            raise PickupError("unknown role %r" % role_name)
        return (entry["staffed_from"] <= now < entry["staffed_until"]
                and self._shift_open(now))

    # ------------------------------------------------------------- occupancy
    def closed_occupant(self):
        return self._closed

    def open_queue(self):
        return list(self._open)

    def who_holds_closed(self):
        """Which role currently occupies the single closed pigeonhole."""
        if self._closed is None:
            return None
        return self._closed.appointment_for or self._closed.holder

    def piece(self, piece_id):
        return self._pieces[piece_id]

    # --------------------------------------------------------------- delivery
    def place_open(self, piece_id, surface, now, *, holder=None,
                   anonymous=False):
        """Hand a piece to the open pigeonhole; never touches the closed one.

        Public waiting pieces queue here and never block closed-slot work."""
        if not self._shift_open(now):
            raise PickupError("shift is closed at minute %s" % now)
        if piece_id in self._pieces:
            raise PickupError("piece_id %r already placed" % piece_id)
        piece = Piece(piece_id, surface, OPEN, holder=holder,
                      anonymous=anonymous)
        self._open.append(piece)
        self._pieces[piece_id] = piece
        self._record("place_open", piece_id, surface.item_no)
        return piece

    def reserve_closed(self, piece_id, surface, now, appointment_for, *,
                       anonymous=False):
        """Reserve the closed pigeonhole for an appointed role ("约领").

        The slot stays occupied by the appointment until the role collects
        or the station releases it."""
        if not self._shift_open(now):
            raise PickupError("shift is closed at minute %s" % now)
        if appointment_for not in self.roles:
            raise PickupError("unknown role %r" % appointment_for)
        if piece_id in self._pieces:
            raise PickupError("piece_id %r already placed" % piece_id)
        if self._closed is not None:
            raise PickupError(
                "closed pigeonhole occupied by %s"
                % (self._closed.appointment_for or self._closed.holder))
        piece = Piece(piece_id, surface, CLOSED,
                      appointment_for=appointment_for,
                      anonymous=anonymous)
        self._closed = piece
        self._pieces[piece_id] = piece
        self._record("reserve_closed", piece_id, appointment_for)
        return piece

    def place_closed(self, piece_id, surface, now, holder, *,
                     anonymous=False):
        """Hand a piece directly into the closed pigeonhole for a holder."""
        if not self._shift_open(now):
            raise PickupError("shift is closed at minute %s" % now)
        if holder not in self.roles:
            raise PickupError("unknown role %r" % holder)
        if self._closed is not None:
            raise PickupError(
                "closed pigeonhole occupied by %s"
                % (self._closed.appointment_for or self._closed.holder))
        piece = Piece(piece_id, surface, CLOSED, holder=holder,
                      anonymous=anonymous)
        self._closed = piece
        self._pieces[piece_id] = piece
        self._record("place_closed", piece_id, holder)
        return piece

    def release_closed(self, piece_id, now, note="appointment released"):
        """Station withdrawal from the closed pigeonhole: free the slot."""
        if not self._shift_open(now):
            raise PickupError("shift is closed at minute %s" % now)
        piece = self._require_closed(piece_id)
        piece.state = WITHDRAWN
        piece.history.append(("withdrawn", CLOSED, note))
        self._closed = None
        self._record("release_closed", piece_id, note)
        return piece

    def withdraw(self, piece_id, now, note="withdrawn by station"):
        """Withdraw any piece from whichever face it sits on."""
        if not self._shift_open(now):
            raise PickupError("shift is closed at minute %s" % now)
        piece = self._pieces[piece_id]
        if piece.state != WAITING:
            raise PickupError("piece %r is not waiting (%s)"
                              % (piece_id, piece.state))
        if piece.face == CLOSED:
            self._require_closed(piece_id)
            self._closed = None
        else:
            self._open.remove(piece)
        piece.state = WITHDRAWN
        piece.history.append(("withdrawn", piece.face, note))
        self._record("withdraw", piece_id, note)
        return piece

    # -------------------------------------------------------------- collection
    def _require_closed(self, piece_id):
        if self._closed is None or self._closed.piece_id != piece_id:
            raise PickupError("piece %r is not in the closed pigeonhole"
                              % piece_id)
        return self._closed

    def collect(self, piece_id, role_name, now):
        """A role actually takes a piece.  The station debits the slot."""
        if not self._role_active(role_name, now):
            raise PickupError(
                "role %r is not staffed or the shift is closed at %s"
                % (role_name, now))
        role = self.roles[role_name]["role"]
        piece = self._pieces[piece_id]
        if piece.state == COLLECTED:
            raise PickupError(
                "piece %r already collected by %r; use recollect()"
                % (piece_id, piece.collected_by))
        if piece.state != WAITING:
            raise PickupError("piece %r is %s" % (piece_id, piece.state))
        if not role.may_use(piece.face):
            raise PickupError(
                "role %r may not use the %s pigeonhole"
                % (role_name, piece.face))
        if piece.face == CLOSED:
            self._require_closed(piece_id)
            bound = piece.appointment_for or piece.holder
            if bound != role_name:
                raise PickupError(
                    "closed piece %r is bound to %r, not %r"
                    % (piece_id, bound, role_name))
            self._closed = None
        else:
            self._open.remove(piece)
        piece.state = COLLECTED
        piece.collected_by = role_name
        piece.history.append(("collected", role_name, now))
        self._record("collect", piece_id, role_name)
        return piece

    def recollect(self, piece_id, role_name, now):
        """Take an already collected piece again (authorized roles only)."""
        if not self._role_active(role_name, now):
            raise PickupError(
                "role %r is not staffed or the shift is closed at %s"
                % (role_name, now))
        role = self.roles[role_name]["role"]
        if not role.can_recollect:
            raise PickupError("role %r may not re-collect" % role_name)
        piece = self._pieces[piece_id]
        if piece.state != COLLECTED:
            raise PickupError("piece %r was never collected" % piece_id)
        if not role.may_use(piece.face):
            raise PickupError(
                "role %r may not use the %s pigeonhole"
                % (role_name, piece.face))
        piece.collected_by = role_name
        piece.history.append(("recollected", role_name, now))
        self._record("recollect", piece_id, role_name)
        return piece

    # ------------------------------------------------------------- visibility
    def visible_pieces(self, role_name):
        """What a role sees when checking its pigeonhole.

        The closed pigeonhole's content is disclosed only to the role it is
        bound to; everyone else just sees that it is occupied.  Open pieces
        are visible to every active role."""
        seen = [p for p in self._open if p.state == WAITING]
        if self._closed is not None:
            bound = self._closed.appointment_for or self._closed.holder
            if bound == role_name:
                seen.append(self._closed)
        return seen

    def closed_disclosed_to(self, role_name):
        """Content of the closed slot as seen by a role (or None)."""
        if self._closed is None:
            return None
        bound = self._closed.appointment_for or self._closed.holder
        return self._closed if bound == role_name else None

    # --------------------------------------------------------------- closeout
    def close(self, now):
        """End the shift; received-but-uncollected pieces remain on record."""
        if now < self.open_until:
            raise PickupError("shift cannot close before %s"
                              % self.open_until)
        uncollected = [p.snapshot() for p in self._pieces.values()
                       if p.state == WAITING]
        self._record("close", "", "uncollected=%d" % len(uncollected))
        return {"shift": self.shift_id, "uncollected": uncollected}

    def review_log(self):
        return list(self.log)

    def snapshot(self):
        return {pid: p.snapshot() for pid, p in self._pieces.items()}
