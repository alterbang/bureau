"""Builders for persisted job results."""


def interrupted_job_result(chat_id):
    return {
        "type": "error",
        "chat_id": chat_id,
        "error_key": "job.interrupted",
        "error_params": {},
        "code": "job.failed",
    }
