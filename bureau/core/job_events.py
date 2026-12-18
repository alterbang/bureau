"""In-memory distribution of job updates."""

import asyncio
import json
import threading
import uuid
from collections import deque


class JobEventHub:
    def __init__(self, loop, *, event_limit=512, byte_limit=4_000_000):
        self.loop = loop
        self.generation = uuid.uuid4().hex
        self.event_limit = event_limit
        self.byte_limit = byte_limit
        self.lock = threading.Lock()
        self.events = deque()
        self.bytes = 0
        self.sequence = 0
        self.waiters = set()
        self.closed = False
        self.delivery_lock = asyncio.Lock()

    def publish(self, event_type, data):
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        size = len(encoded.encode("utf-8"))
        with self.lock:
            if self.closed:
                return
            self.sequence += 1
            event = (self.sequence, event_type, encoded, size)
            self.events.append(event)
            self.bytes += size
            while self.events and (
                len(self.events) > self.event_limit or self.bytes > self.byte_limit
            ):
                self.bytes -= self.events.popleft()[3]
            waiters = tuple(self.waiters)
        for waiter in waiters:
            self.loop.call_soon_threadsafe(waiter.set)

    def publish_threadsafe(self, event_type, data):
        self.loop.call_soon_threadsafe(self.publish, event_type, data)

    def close(self):
        with self.lock:
            self.closed = True
            waiters = tuple(self.waiters)
        for waiter in waiters:
            self.loop.call_soon_threadsafe(waiter.set)

    def cursor(self):
        with self.lock:
            return self.sequence

    def _parse_cursor(self, value):
        if not isinstance(value, str):
            return None
        generation, separator, raw_sequence = value.partition(":")
        if (
            not separator or generation != self.generation
            or len(raw_sequence) > 20 or not raw_sequence.isascii()
            or not raw_sequence.isdecimal()
        ):
            return None
        sequence = int(raw_sequence)
        with self.lock:
            oldest = self.events[0][0] if self.events else self.sequence + 1
            if sequence > self.sequence or sequence < oldest - 1:
                return None
        return sequence

    def _event_id(self, sequence):
        return f"{self.generation}:{sequence}"

    async def stream(self, snapshot, cursor=None, *, heartbeat=15):
        waiter = asyncio.Event()
        with self.lock:
            self.waiters.add(waiter)
        try:
            sequence = self._parse_cursor(cursor) if cursor is not None else None
            if cursor is not None and sequence is None:
                yield "event: resync\ndata: {}\n\n"
                sequence, frame = await self._snapshot_event(snapshot)
                yield frame
            elif cursor is None:
                sequence, frame = await self._snapshot_event(snapshot)
                yield frame

            while True:
                with self.lock:
                    oldest = self.events[0][0] if self.events else self.sequence + 1
                    if sequence < oldest - 1:
                        events = None
                    else:
                        events = [event for event in self.events if event[0] > sequence]
                    waiter.clear()
                    closed = self.closed
                if events is None:
                    yield "event: resync\ndata: {}\n\n"
                    sequence, frame = await self._snapshot_event(snapshot)
                    yield frame
                    continue
                if events:
                    for event in events:
                        sequence = event[0]
                        yield self._format_event(*event)
                    continue
                if closed:
                    return
                try:
                    await asyncio.wait_for(waiter.wait(), timeout=heartbeat)
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            with self.lock:
                self.waiters.discard(waiter)

    async def _snapshot_event(self, snapshot):
        async with self.delivery_lock:
            sequence = self.cursor()
            data = await snapshot()
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        return sequence, self._format_event(
            sequence, "snapshot", encoded, len(encoded.encode("utf-8")),
        )

    def _format_event(self, sequence, event_type, encoded, _size):
        return (
            f"id: {self._event_id(sequence)}\n"
            f"event: {event_type}\n"
            f"data: {encoded}\n\n"
        )
