"""Access to the Bureau instance async loop."""

import asyncio
import concurrent.futures
import contextvars
import inspect
import sys
import threading


class AsyncHostError(RuntimeError):
    """Error while starting or managing the async host."""


class AsyncHostClosedError(AsyncHostError):
    """The host no longer accepts new operations."""


class AsyncHostTimeoutError(TimeoutError):
    """Timed out while waiting for a host operation."""


def iterate_sync(host, iterator):
    """Consume an iterator belonging to the host from the calling thread."""
    try:
        while True:
            try:
                yield host.run(iterator.__anext__, timeout=None)
            except StopAsyncIteration:
                return
    finally:
        host.run(iterator.aclose, timeout=30)


class AsyncHost:
    def __init__(self, *, name="bureau-async-host", thread_factory=threading.Thread):
        self.name = name
        self.thread_factory = thread_factory
        self.lock = threading.Lock()
        self.close_lock = threading.Lock()
        self.loop = None
        self.thread = None
        self.failure = None
        self.closing = False
        self._ready = threading.Event()
        self._startup_error = None
        self._borrowed_loop = False

    @classmethod
    def from_running_loop(cls):
        host = cls()
        host.loop = asyncio.get_running_loop()
        host.thread = threading.current_thread()
        host._borrowed_loop = True
        return host

    @property
    def started(self):
        return self.loop is not None and self.thread is not None

    def start(self):
        with self.lock:
            if self.closing:
                raise AsyncHostClosedError("host asincrono in chiusura")
            if self.failure:
                raise AsyncHostError(self.failure)
            if self._borrowed_loop:
                if self.loop is None or not self.loop.is_running():
                    raise AsyncHostError("loop del server non disponibile")
                return
            if self.thread is None:
                self._ready.clear()
                self._startup_error = None
                thread = self.thread_factory(
                    target=self._run, name=self.name, daemon=True,
                )
                self.thread = thread
                try:
                    thread.start()
                except BaseException as exc:
                    self.thread = None
                    self.failure = f"avvio dell'host asincrono fallito: {exc}"
                    self._startup_error = exc
                    self._ready.set()
                    raise

        if not self._ready.wait(10):
            with self.lock:
                self.failure = "avvio dell'host asincrono scaduto"
                self.closing = True
            raise AsyncHostError(self.failure)
        if self._startup_error is not None:
            with self.lock:
                self.failure = f"avvio dell'host asincrono fallito: {self._startup_error}"
                self.closing = True
            raise AsyncHostError(self.failure) from self._startup_error
        with self.lock:
            if self.closing:
                raise AsyncHostClosedError("host asincrono in chiusura")
            if self.failure:
                raise AsyncHostError(self.failure)
            if self.loop is None:
                raise AsyncHostError("host asincrono non disponibile")

    def _run(self):
        loop = None
        try:
            if sys.platform == "win32":
                loop = asyncio.ProactorEventLoop()
            else:
                loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            with self.lock:
                self.loop = loop
                should_run = not self.closing
            self._ready.set()
            if should_run:
                loop.run_forever()
        except BaseException as exc:
            self._startup_error = exc
            self._ready.set()
            with self.lock:
                if not self.closing:
                    self.failure = f"host asincrono terminato: {exc}"
        finally:
            if loop is not None:
                asyncio.set_event_loop(None)
                if not loop.is_closed():
                    loop.close()
            with self.lock:
                if self.thread is threading.current_thread():
                    self.loop = None
                    self.thread = None

    def submit(self, operation):
        if threading.current_thread() is self.thread:
            self._close_coroutine(operation)
            raise AsyncHostError("non invocare il ponte sincrono dal loop asincrono")
        try:
            self.start()
        except BaseException:
            self._close_coroutine(operation)
            raise
        with self.lock:
            if self.closing or self.loop is None:
                self._close_coroutine(operation)
                raise AsyncHostClosedError("host asincrono non disponibile")
            loop = self.loop
            coroutine = operation if inspect.iscoroutine(operation) else self._as_coroutine(operation)
            try:
                return contextvars.Context().run(
                    asyncio.run_coroutine_threadsafe, coroutine, loop,
                )
            except RuntimeError as exc:
                coroutine.close()
                if coroutine is not operation:
                    self._close_coroutine(operation)
                raise AsyncHostError("impossibile schedulare lavoro sull'host") from exc

    def run(self, operation, timeout=30):
        future = self.submit(operation)
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError as exc:
            if future.done() and not future.cancelled() and future.exception() is exc:
                raise
            future.cancel()
            raise AsyncHostTimeoutError(
                "tempo scaduto in attesa dell'host asincrono; esito dell'operazione incerto"
            ) from exc

    @staticmethod
    def _close_coroutine(operation):
        if inspect.iscoroutine(operation):
            operation.close()

    @staticmethod
    async def _as_coroutine(operation):
        if not callable(operation):
            raise TypeError("l'operazione dell'host deve essere una coroutine o una factory")
        awaitable = operation()
        if not inspect.isawaitable(awaitable):
            raise TypeError("la factory dell'host deve restituire un awaitable")
        return await awaitable

    def close(self, timeout=40):
        if threading.current_thread() is self.thread:
            raise AsyncHostError("l'host non può essere chiuso dal proprio loop")
        with self.close_lock:
            self._close(timeout)

    def _close(self, timeout):
        with self.lock:
            if self._borrowed_loop:
                self.closing = True
                self.loop = self.thread = None
                return
            if self.closing:
                thread = self.thread
                loop = self.loop
            elif self.thread is None:
                self.closing = True
                self.loop = self.thread = None
                return
            else:
                self.closing = True
                thread, loop = self.thread, self.loop
        if thread is None:
            return
        if loop is None:
            thread.join(timeout=timeout)
            if thread.is_alive():
                self.failure = "thread dell'host asincrono non terminato"
                raise AsyncHostError(self.failure)
            return
        async def shutdown():
            current = asyncio.current_task()
            pending = [
                task for task in asyncio.all_tasks()
                if task is not current and not task.done()
            ]
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            await loop.shutdown_asyncgens()
            await loop.shutdown_default_executor()

        try:
            asyncio.run_coroutine_threadsafe(shutdown(), loop).result(timeout)
        except concurrent.futures.TimeoutError as exc:
            raise AsyncHostTimeoutError("chiusura dell'host asincrono scaduta") from exc
        finally:
            if loop.is_running():
                loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=5)
        if thread.is_alive():
            self.failure = "thread dell'host asincrono non terminato"
            raise AsyncHostError(self.failure)
        with self.lock:
            self.loop = self.thread = None
