"""Offline stand-in for Claude: no key, no network, deterministic.

It gives generic, safe first checks per category so the whole flow (KB miss ->
model answer -> knowledge gap logged -> ticket offered) can be run and tested.
Its wording shows the shape of an answer, not the live model's quality.
"""

from __future__ import annotations

from .base import FallbackRequest

GENERIC = {
    "network": ["Check whether co-workers near you have the same problem.",
                "Restart the device and reconnect to the staff network."],
    "printer": ["Check the printer is on with no error light.",
                "Turn it off and on, then print one test page."],
    "pc": ["Check the UPS and every cable at both ends.", "Restart the PC."],
    "opera": ["Note the guest and folio you were working on.", "Log out and in again."],
    "pos": ["Tell your supervisor and note the check number.",
            "Check whether other workstations in the outlet work."],
    "email": ["Check that websites load.", "Close and reopen Outlook."],
    "phone": ["Check the handset and wall cables.", "Try a nearby phone."],
    "access": ["Check Caps Lock and the user ID you typed.",
               "Don't keep retrying: too many tries lock the account."],
    "software": ["Software installs need a ticket and your department head's approval."],
    "cctv": ["Note the camera location and the time of the footage you need."],
    "other": ["Restart the device you're using.",
              "Write down any error message exactly as it appears."],
}


class MockAdapter:
    name = "mock (offline)"

    def __init__(self) -> None:
        self.calls = 0

    def answer(self, req: FallbackRequest) -> str:
        self.calls += 1
        steps = GENERIC.get(req.category, GENERIC["other"])
        lines = ["I don't have an MIS-approved article for this yet. Safe first checks:"]
        lines += [f"{i}. {s}" for i, s in enumerate(steps, 1)]
        manual = [sn for sn in req.snippets if sn.get("man_no")]
        if manual:
            # No live model: show the closest manual text so the person still gets
            # the maker's own words (it is labelled as not checked by MIS).
            sn = manual[0]
            lines += ["", f"From the manual ({sn['source']}, {sn['title']}):", sn["text"]]
        return "\n".join(lines)
