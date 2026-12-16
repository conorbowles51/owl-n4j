"""What a locked check raises. ``code`` is stable; ``message`` is shown to the person."""

MESSAGES = {
    "no_licence": "Loupe is not activated on this machine. Enter the activation code to start it.",
    "bad_licence": "The licence on this machine is not valid. Activate Loupe again.",
    "bad_lease": "The licence check on this machine is not valid. Connect to the activation server to renew it.",
    "not_yet": "The licence has not started yet.",
    "licence_expired": "The licence has expired. Your case data is untouched. A renewed licence opens Loupe again.",
    "lease_expired": "Loupe has not reached the activation server in time. Connect this machine to the internet, or "
                     "load a renewal file.",
    "revoked": "The licence has been stopped. Your case data is untouched.",
    "other_machine": "This licence belongs to a different machine.",
    "clock": "This machine's clock is wrong. Set the correct time, then renew the licence check.",
    "records_missing": "The licence records on this machine are missing. Connect to the activation server to renew them.",
    "records_unwritable": "Loupe cannot save its licence records. Check that the licence folder can be written to.",
    "changed_files": "Loupe's program files have changed since they were built. Install Loupe again.",
    "feature": "The licence does not cover this part of Loupe.",
    "check_failed": "The licence could not be checked. Loupe stays locked until it can be.",
}


class LicenceLocked(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        self.message = MESSAGES.get(code, MESSAGES["check_failed"])
        super().__init__(self.message)

    def __reduce__(self):
        return (LicenceLocked, (self.code,))
