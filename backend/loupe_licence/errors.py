"""What a locked check raises. ``code`` is stable; ``message`` is shown to the person."""
from datetime import datetime, timezone

MESSAGES = {
    "no_licence": "Loupe is not activated on this machine. To activate it, run this command on the machine, with your "
                  "activation code in place of CODE: sudo loupe licence activate CODE",
    "bad_licence": "The licence on this machine is not valid. Ask for a new activation code, then run this command "
                   "on the machine: sudo loupe licence activate CODE",
    "bad_lease": "The licence check on this machine is not valid. Connect the machine to the internet, then run: "
                 "sudo loupe licence renew",
    "not_yet": "The licence has not started yet.",
    "licence_expired": "The licence ended on {day}. Your case data is untouched. A renewed licence opens Loupe again.",
    "lease_expired": "Loupe could not renew its licence check since {time}. Connect this machine to the internet, or "
                     "load a renewal file with: sudo loupe licence install FILE. Your case data is untouched.",
    "revoked": "The licence has been stopped. Your case data is untouched.",
    "other_machine": "This licence belongs to a different machine.",
    "clock": "This machine's clock is wrong. Set the correct time, then run: sudo loupe licence renew",
    "records_missing": "The licence records on this machine are missing. Connect the machine to the internet, then "
                       "run: sudo loupe licence renew",
    "records_unwritable": "Loupe cannot save its licence records. Check that the licence folder can be written to.",
    "changed_files": "Loupe's program files have changed since they were built. Install Loupe again.",
    "feature": "The licence does not cover this part of Loupe.",
    "check_failed": "The licence could not be checked. Loupe stays locked until it can be.",
}


class LicenceLocked(RuntimeError):
    def __init__(self, code: str, when: int = 0):
        self.code, self.when = code, when
        moment = datetime.fromtimestamp(when, timezone.utc)
        self.message = MESSAGES.get(code, MESSAGES["check_failed"]).format(
            day=f"{moment.day} {moment:%B %Y}", time=f"{moment.day} {moment:%B %Y, %H:%M} UTC")
        super().__init__(self.message)

    def __reduce__(self):
        return (LicenceLocked, (self.code, self.when))
