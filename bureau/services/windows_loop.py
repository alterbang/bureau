"""Windows event loop that keeps listening after an aborted connection."""

import asyncio
import logging

logger = logging.getLogger(__name__)

# The client dropped the connection before it could be accepted.
_ERROR_NETNAME_DELETED = 64


class _ResilientProactor(asyncio.IocpProactor):
    def accept(self, listener):
        # asyncio closes the listening socket on any accept error, leaving the
        # process alive but unreachable, so retry this per-connection failure.
        async def accept():
            while True:
                try:
                    return await asyncio.IocpProactor.accept(self, listener)
                except OSError as exc:
                    if (getattr(exc, "winerror", None) != _ERROR_NETNAME_DELETED
                            or listener.fileno() == -1):
                        raise
                    logger.warning("Connessione interrotta durante l'accettazione")
                    await asyncio.sleep(0)

        return asyncio.ensure_future(accept(), loop=self._loop)


def new_event_loop():
    return asyncio.ProactorEventLoop(_ResilientProactor())
