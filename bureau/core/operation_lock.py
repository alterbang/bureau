"""Loop lock for synchronous operations executed entirely on a worker."""

import asyncio


class OperationLock:
    def __init__(self, host):
        self.host = host
        self.lock = asyncio.Lock()

    def acquire(self):
        self.host.run(self.lock.acquire, timeout=None)

    def release(self):
        async def unlock():
            self.lock.release()

        self.host.run(unlock, timeout=None)

    def __enter__(self):
        self.acquire()

    def __exit__(self, *_):
        self.release()
