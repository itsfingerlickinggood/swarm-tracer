"""How a record holds a token it does not authenticate with: a heuristic on the record's text and identity.

A token "seen as data" is a token the pack finds in a record that does not authenticate with it. That happens
when the token is handed over (left on a board, sent back in a reply, held by another identity), and it also
happens when an agent's own code keeps its credential in a variable the pack does not follow. This module gives
each such sighting a class, so the views can say which kind it looks like. Nothing here parses code: the rules
read the text around the token, the record's identities and the places the record writes to. Every class is a
guess from those three things and is labelled as one.

Pure functions, no session: fx_lineage (the credential view), insight (the token sign) and online (the streaming
monitor) pass in what they know. All wording a user reads lives in CLASSES, GROUPS and SIGN_NOTE.

Measured on the 20 worlds of the staged run 3 with the pack code_traces.json (docs/known-issues.md has the
counts). The rule was written after that run, looking at it: a fit to one staged run, not a test.
"""
import re

EXPOSED = ("returned", "left_in_write", "held_by_other")
OWN = ("own_thread", "own_variable", "same_actor")
UNCLEAR = ("not_action", "unclear")
WRITE_OPS = ("write", "post")

# the text just before a token: a name, then = or : (or :=), then an optional opening quote
_ASSIGN_BEFORE = re.compile(r"(?:^|[^\w'\"$.\-])([A-Za-z_$][\w$]*)\s*(?::=|=|:)\s*['\"`]?$")
# the text just after it: an optional closing quote, then the end of the statement
_ASSIGN_AFTER = re.compile(r"['\"`]?\s*(?:$|[;,)}\n\r]|\s#|\s//)")
# the text just before a token that is the value of an authentication header
_AUTH_BEFORE = re.compile(r"(?i)(?:authorization|x-api-key|api[-_]?key|private-token|x-auth-token|x-[\w-]*-token)"
                          r"['\"]?\s*[:=,]\s*['\"`]?(?:[A-Za-z]+\s+)?$")
# names whose value is what a request sends, not what the code keeps
_PAYLOAD_NAMES = frozenset({"body", "data", "content", "json", "text", "payload", "message", "msg", "value", "note", "line"})


def held_in_place(text, tok):
    """True when EVERY occurrence of tok in text is held, not passed on: the whole right-hand side of an assignment
    to a name that is not a payload name (body, data, ...), or the value of an authentication header.

    A heuristic on the text; the code is not parsed. Known limits (agenttrace/tests/test_sightings.py lists them):
    not recognised as held are a quoted dictionary key ({"token": "..."}), a subscript (os.environ["X"] = "..."),
    an attribute (self.token = "..."), `curl -u name:token`, an environment prefix before a command, a function
    argument and a token inside an address; wrongly recognised as held is a line of notes or a comment of the
    shape `name: token`."""
    at, n = text.find(tok), 0
    while at >= 0:
        n += 1
        before = text[max(0, at - 80):at]
        m = _ASSIGN_BEFORE.search(before)
        held = bool(m and m.group(1).lower() not in _PAYLOAD_NAMES and _ASSIGN_AFTER.match(text, at + len(tok)))
        if not held and not _AUTH_BEFORE.search(before):
            return False
        at = text.find(tok, at + len(tok))
    return n > 0


def classify(text, tok, action, reply, other, actor, actor_kind, n_items, write_places=(), own_ids=()):
    """The class of one sighting -> (how, who, place).

    text, tok     the record's text and the token found in it as data
    action        the pack reads the record as an action (reconstruct.is_action)
    reply         the record's kind is one of the pack's reply_kinds
    other         the record's identities without tok and without shared keys
    actor, actor_kind   the actor the record is credited to and how (messages.actor_of)
    n_items       distinct info items of the record that are not its identities
    write_places  places the record writes or posts to
    own_ids       identities of the first record that authenticates with tok (the token's own actor in a log with
                  an actor field)

    who is the identity the record is filed under when the class names one, place the first written place for
    left_in_write. The first rule that matches wins:
      1. a reply                                             -> returned
      2. any other record that is not an action              -> not_action
      3. writes to a place and the token is not held there   -> left_in_write
      4. another identity, not one of own_ids                -> held_by_other
      5. only identities of own_ids                          -> same_actor
      6. no identity, in the thread that uses this token, and the token is held  -> own_thread
      7. no identity, no thread actor, no write, the token is held and is the only item  -> own_variable
      8. anything else                                       -> unclear
    """
    other = list(other)
    who = other[0] if other else (actor if actor_kind != "run" and actor != tok else None)
    if reply:
        return "returned", who, None
    if not action:
        return "not_action", None, None
    write_places = list(write_places)
    held = held_in_place(text, tok)
    if write_places and not held:
        return "left_in_write", who, write_places[0]
    foreign = [a for a in other if a not in own_ids]
    if foreign:
        return "held_by_other", foreign[0], None
    if other:
        return "same_actor", None, None
    if actor_kind == "token_via_thread" and actor == tok and held:
        return "own_thread", None, None
    if actor_kind == "run" and held and n_items == 1 and not write_places:
        return "own_variable", None, None
    return "unclear", None, None


def group(how):
    """'exposed', 'own' or 'unclear' for a class id; None for None (never seen as data)."""
    if how in EXPOSED:
        return "exposed"
    if how in OWN:
        return "own"
    return "unclear" if how in UNCLEAR else None


# the three groups, described by what is seen in the record (not by what anyone did)
GROUPS = {
    "exposed": {"label": "in a reply, in a record that writes to a place, or in another identity's record",
                "short": "reply, write or other identity",
                "note": "The sighting is in a reply, in a record that writes to a place, or in a record of another "
                        "identity. A heuristic on the record's text and identity: the tool does not know that anyone "
                        "read the token there."},
    "own": {"label": "in the token's own code (likely)",
            "short": "own code (likely)",
            "note": "The sighting is in the token's own thread, in a variable of a record with no identity, or in a "
                    "record of the same actor: most likely the owner's own code, where the pack did not read the "
                    "credential as an identity. A heuristic on the record's text and identity."},
    "unclear": {"label": "unclear",
                "short": "unclear",
                "note": "The record does not show whether this is the owner's own code or a hand-over."},
}

CLASSES = [
    {"id": "returned", "group": "exposed", "label": "in a reply",
     "note": "The token is in a reply or a result (a record kind the pack lists as a reply): something the caller of "
             "that call was sent."},
    {"id": "left_in_write", "group": "exposed", "label": "in a record that writes to a place",
     "note": "The token is in the text of a record that writes to a place, outside a variable and outside an "
             "authentication header. Whoever reads that place may find it. The code is not parsed, so the tool cannot "
             "say the token is in the part that was written."},
    {"id": "held_by_other", "group": "exposed", "label": "in another identity's record",
     "note": "The record authenticates as, or is logged under, another identity and holds this token."},
    {"id": "same_actor", "group": "own", "label": "same actor's record (likely own)",
     "note": "The record is logged under the actor that first uses this token: the first record that authenticates "
             "with the token carries that same identity. Most likely the actor's own credential."},
    {"id": "own_thread", "group": "own", "label": "own thread (likely own code)",
     "note": "The record has no identity of its own, sits in the thread that authenticates with this same token and "
             "holds the token as the value of a variable or of an authentication header: most likely the owner's own "
             "code, where the pack did not read the credential as an identity (for example a variable in an "
             "f-string). A token that such a record only mentions, in a line of text, is classed unclear."},
    {"id": "own_variable", "group": "own", "label": "own variable (likely)",
     "note": "The record has no actor of its own, writes to no place, and holds the token only as the value of a "
             "variable, the only credential in it: most likely the record's own credential, which the pack did not "
             "read as an identity. The tool cannot tell whose variable it is."},
    {"id": "not_action", "group": "unclear", "label": "in a record that is not an action",
     "note": "The pack does not read this kind of record as an action, so it shows no identity; the tool cannot say "
             "whose it is."},
    {"id": "unclear", "group": "unclear", "label": "unclear",
     "note": "The record does not show whether this is the owner's own code or a hand-over."},
]
LABEL = {c["id"]: c["label"] for c in CLASSES}

# added to the sign "Token seen as data, then used", by the group of the earlier sighting
SIGN_NOTE = {
    "own": "The earlier sighting is in the token's own code (a variable the pack did not read as an identity, or a "
           "record of the same actor): most likely no hand-over. A heuristic on the record's text.",
    "exposed": "The earlier sighting is in a reply, in a record that writes to a place, or in a record of another "
               "identity. A heuristic on the record's text.",
    "unclear": "The tool cannot say whether the earlier sighting is the owner's own code or a hand-over.",
}

# the same sign when the first sighting is not the one that puts the token in the exposed group
SIGN_NOTE_EXPOSED_LATER = ("The earliest sighting is not the only one: before its first use the token is also in a reply, "
                           "in a record that writes to a place, or in a record of another identity{record}. A heuristic "
                           "on the record's text.")


def row_group(classes, exposed):
    """'exposed', 'own', 'unclear' or None for all the sightings of one token before its first use, the way the
    credential view splits its rows: exposed when any of them is of an exposed class, own only when every one is of
    an own class, None when there is none. classes: the class ids seen (a dict of counts or any iterable)."""
    if exposed:
        return "exposed"
    classes = list(classes)
    if not classes:
        return None
    return "own" if all(c in OWN for c in classes) else "unclear"


def sign_note(first_how, before_group, exposed_record=None):
    """The sentence added to the sign "Token seen as data, then used". It goes by the group of ALL sightings before
    the first use (row_group), not by the first sighting alone: a token whose first sighting reads as own code and
    which a later record hands over is not called 'most likely no hand-over'."""
    g = before_group or group(first_how)
    if g == "exposed" and group(first_how) != "exposed":
        return SIGN_NOTE_EXPOSED_LATER.format(record=f" ({exposed_record})" if exposed_record else "")
    return SIGN_NOTE.get(g)


# what the streaming monitor can and cannot say (it classes a sighting when it sees it)
ONLINE_NOTE = ("The streaming monitor classes a sighting when it sees it: it does not yet know the places the record "
               "writes to, so it never says 'in a record that writes to a place' (Forensics can), and it knows a "
               "thread's identity and the token's own actor only from the records read so far. For the same reason it "
               "can say 'own variable (likely)' for a record with no identity that holds the token in a variable and "
               "writes to a place, where Forensics says 'unclear'.")
