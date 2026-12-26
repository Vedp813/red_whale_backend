from enum import Enum


class TaskStatus(Enum):
    """
    task_type is a field in payload that is sent to UI, which is then used by UI to understand the kind of payload sent.
    """
    NOT_DONE = "NOT_DONE"
    DONE = "DONE"
