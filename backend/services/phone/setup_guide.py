"""Who settles each item on a phone's Set up page, what it means and what happens if it is left (users' notes of
1 Dec 2026: the screen did not say which items were for investigators and which for technical staff).

Investigators decide what changes what the evidence says: whose phone it is, the zone its clock was on, the zone of
times written with none. The system owner handles how Loupe read the report (field readings, mappings, a report that
differs from what was read). Each item states Loupe's default and what happens if nobody acts. ``needs_person`` counts
the items that wait for an investigator; the overview links to Set up only when it is above zero.
"""
from __future__ import annotations

INVESTIGATOR = "investigator"
SYSTEM_OWNER = "system_owner"

# kind: (who, what it means, what happens if it is left, whether it waits for a person)
GUIDE = {
    "owner": (INVESTIGATOR,
              "Whose phone this is decides which side of each conversation is the owner's, and which person the "
              "phone's own number belongs to.",
              "Until someone sets it, messages show by number and the views by person stay off.", True),
    "zone": (INVESTIGATOR,
             "The time zone the phone's clock was set to. Every time keeps its moment either way; this changes only "
             "how times read when a list is set to the phone's own zone.",
             "Left as it is, times show in the case time zone ({case_zone}). Nothing else changes.", False),
    "offsetless": (INVESTIGATOR,
                   "Some times in the report were written without a time zone, so Loupe cannot place them. Choosing "
                   "the zone the phone was in places them; each one says it came from that choice.",
                   "Left as it is, those messages and calls have no time and are listed after the dated ones.", True),
    "reconciliation": (SYSTEM_OWNER,
                       "The report lists a different number of records than Loupe read. The system owner checks the "
                       "report and reads it again.",
                       "Left as it is, the phone says it may be incomplete. Nothing read is lost.", True),
    "readings": (SYSTEM_OWNER,
                 "How Loupe read some fields of this report, for example which column holds the sender. A check by the "
                 "system owner confirms each reading.",
                 "Left as it is, records read this way keep a small mark. Nothing is hidden or changed.", False),
}

WHO_WORDS = {INVESTIGATOR: "An investigator decides", SYSTEM_OWNER: "The system owner handles"}


def explain(need: dict, case_zone_name: str) -> dict:
    """The need with ``who``, ``means``, ``if_left``, ``waits`` (it waits for a person) and ``who_words`` added."""
    who, means, if_left, waits = GUIDE.get(need.get("kind"), (SYSTEM_OWNER, "", "", False))
    return {**need, "who": who, "who_words": WHO_WORDS[who], "means": means,
            "if_left": if_left.format(case_zone=case_zone_name), "waits": waits}


def needs_person(needs: list) -> int:
    """Items that wait for an investigator: the overview links to Set up only when this is above zero."""
    return sum(1 for n in needs if n.get("who") == INVESTIGATOR and n.get("waits"))
