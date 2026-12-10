class CoreBankingError(Exception):
    """Static diagnostic codes only: never store upstream response bodies here."""

    code = "core_banking_error"

    def __init__(self):
        super().__init__(self.code)


class CoreUnavailable(CoreBankingError):
    code = "core_unavailable"


class CoreAuthenticationError(CoreBankingError):
    code = "core_authentication_failed"


class CoreProtocolError(CoreBankingError):
    code = "core_invalid_response"


class CoreNotFound(CoreBankingError):
    code = "core_resource_not_found"


class CoreRejected(CoreBankingError):
    code = "core_command_rejected"


class CoreOutcomeUnknown(CoreBankingError):
    code = "core_command_outcome_unknown"
