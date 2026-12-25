class JobError(Exception):
    """A problem the person can act on. The message is shown to them."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status
