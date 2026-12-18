"""Statistiche locali e attribuzione dei consumi Copilot."""

import concurrent.futures
import json
import math
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError, localized_message


class StatisticsUnavailable(RuntimeError):
    """Local statistics are unreadable or do not have a valid schema."""


class StatisticsRequestError(ValueError):
    def __init__(self, message, key):
        super().__init__(message)
        self.key = key


class UsageStatisticsService:
    """Legge consumi locali e attribuisce crediti alle risposte native."""

    cache_ttl = 60

    def __init__(
        self, *, config, get_db, logger, message_timestamp,
        nonnegative_number, timezone_resolver=None, monotonic=time.monotonic,
        sdk_availability_error=None, run_sdk_operation=None,
        provider_registry=None, valid_session_id=None,
        session_statistics_busy=(),
    ):
        self.config = config
        self.get_db = get_db
        self.logger = logger
        self.message_timestamp = message_timestamp
        self.nonnegative_number = nonnegative_number
        self.timezone_resolver = timezone_resolver
        self.monotonic = monotonic
        self.sdk_availability_error = sdk_availability_error
        self.run_sdk_operation = run_sdk_operation
        self.provider_registry = provider_registry
        self.valid_session_id = valid_session_id
        self.session_statistics_busy = session_statistics_busy
        self._statistics_cache_lock = threading.Lock()
        self._statistics_cache = {}
        self._model_catalog_cache_lock = threading.Lock()
        self._model_catalog_cache = {}

    def statistics_timezone(self):
        if self.timezone_resolver is not None:
            return self.timezone_resolver()
        timezone_name = os.environ.get("TZ", "").lstrip(":")
        if timezone_name:
            try:
                return ZoneInfo(timezone_name)
            except ZoneInfoNotFoundError:
                pass
        localtime = Path("/etc/localtime")
        try:
            resolved = str(localtime.resolve())
            marker = "/zoneinfo/"
            if marker in resolved:
                return ZoneInfo(resolved.split(marker, 1)[1])
        except (OSError, ZoneInfoNotFoundError):
            pass
        try:
            timezone_name = Path("/etc/timezone").read_text(
                encoding="utf-8",
            ).strip()
            if timezone_name:
                return ZoneInfo(timezone_name)
        except (OSError, ZoneInfoNotFoundError):
            pass
        try:
            with localtime.open("rb") as timezone_file:
                return ZoneInfo.from_file(timezone_file, key="server-local")
        except (OSError, ValueError):
            pass
        return datetime.now().astimezone().tzinfo or timezone.utc

    def current_statistics_month(self, tz):
        return datetime.now(tz).strftime("%Y-%m")

    def validate_statistics_month(self, value, tz):
        if value is None:
            return self.current_statistics_month(tz)
        if (not isinstance(value, str)
                or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value)):
            raise StatisticsRequestError(
                "mese non valido: usa YYYY-MM", "api.statistics.invalidMonth",
            )
        if int(value[:4]) < 1:
            raise StatisticsRequestError(
                "mese non valido: usa YYYY-MM", "api.statistics.invalidMonth",
            )
        if value > self.current_statistics_month(tz):
            raise StatisticsRequestError(
                "il mese selezionato non può essere futuro",
                "api.statistics.futureMonth",
            )
        return value

    @staticmethod
    def ai_credits_from_nano_aiu(value):
        if value is None:
            return None
        amount = format(Decimal(str(value)) / Decimal(1_000_000_000), "f")
        if "." in amount:
            amount = amount.rstrip("0").rstrip(".")
        return amount or "0"

    @staticmethod
    def _statistics_bucket():
        return {
            "events": 0,
            "cost_total": 0,
            "valid_cost_events": 0,
            "cost_partial": False,
            "tokens": {
                "input": 0, "output": 0, "cache_read": 0, "cache_write": 0,
            },
            "valid_tokens": {
                "input": 0, "output": 0, "cache_read": 0, "cache_write": 0,
            },
        }

    @staticmethod
    def _add_statistics_row(bucket, row, cost_column="total_nano_aiu"):
        bucket["events"] += 1
        amount = row[cost_column]
        valid_cost = type(amount) is int and amount >= 0
        if cost_column == "cost_usd":
            valid_cost = (
                type(amount) in (int, float)
                and math.isfinite(amount)
                and amount >= 0
            )
            if valid_cost:
                # Le differenze tra costi cumulativi float lasciano residui oltre la decima cifra.
                amount = Decimal(str(round(amount, 10)))
        if valid_cost:
            bucket["cost_total"] += amount
            bucket["valid_cost_events"] += 1
        else:
            bucket["cost_partial"] = True
        for name, column in (
            ("input", "input_tokens"),
            ("output", "output_tokens"),
            ("cache_read", "cache_read_tokens"),
            ("cache_write", "cache_write_tokens"),
        ):
            value = row[column]
            if type(value) is int and value >= 0:
                bucket["tokens"][name] += value
                bucket["valid_tokens"][name] += 1

    def _statistics_totals(
        self, bucket, token_columns, source_incomplete=False, cost_key="credits",
    ):
        event_count = bucket["events"]
        if not event_count:
            credits = None if source_incomplete else "0"
            cost_partial = source_incomplete
        else:
            credits = (
                (format(bucket["cost_total"], "f") if cost_key == "cost_usd"
                 else self.ai_credits_from_nano_aiu(bucket["cost_total"]))
                if bucket["valid_cost_events"] else None
            )
            cost_partial = bucket["cost_partial"] or source_incomplete
        tokens = {}
        token_partial = {}
        for name in ("input", "output", "cache_read", "cache_write"):
            if name not in token_columns:
                tokens[name] = None
                token_partial[name] = False
            elif not event_count:
                tokens[name] = None if source_incomplete else 0
                token_partial[name] = source_incomplete
            else:
                count = bucket["valid_tokens"][name]
                tokens[name] = bucket["tokens"][name] if count else None
                token_partial[name] = count != event_count or source_incomplete
        return {
            "events": event_count,
            cost_key: credits,
            "cost_partial": cost_partial,
            "tokens": tokens,
            "tokens_partial": token_partial,
        }

    def _load_local_statistics(self, month, tz):
        year, month_number = map(int, month.split("-"))
        start = datetime(year, month_number, 1, tzinfo=tz)
        next_month = (
            datetime(year + 1, 1, 1, tzinfo=tz)
            if month_number == 12 else
            datetime(year, month_number + 1, 1, tzinfo=tz)
        )
        today = datetime.now(tz).date()
        last_day = min(next_month.date() - timedelta(days=1), today)
        query_start = start.astimezone(timezone.utc) - timedelta(days=2)
        query_end = next_month.astimezone(timezone.utc) + timedelta(days=2)
        query_start_text = query_start.strftime("%Y-%m-%dT%H:%M:%S") + "Z"
        query_end_text = query_end.strftime("%Y-%m-%dT%H:%M:%S") + "Z"
        module = (
            self.provider_registry.module("copilot")
            if self.provider_registry else None
        )
        if module is None:
            raise LocalizedRuntimeError("api.statistics.copilotUnavailable")
        try:
            columns, rows = module.read_local_usage_events(
                query_start_text, query_end_text,
            )
        except RuntimeError as exc:
            if isinstance(exc, LocalizedError):
                raise
            raise StatisticsUnavailable(str(exc)) from exc
        data_rows = []
        invalid_timestamps = 0
        for row in rows:
            timestamp = self.message_timestamp(row["created_at"])
            if timestamp is None:
                invalid_timestamps += 1
                continue
            local_timestamp = timestamp.astimezone(tz)
            if (
                local_timestamp.strftime("%Y-%m") == month
                and local_timestamp.date() <= last_day
            ):
                data_rows.append((
                    row, local_timestamp.date().isoformat(),
                ))

        days = {}
        current_day = start.date()
        while current_day <= last_day:
            days[current_day.isoformat()] = self._statistics_bucket()
            current_day += timedelta(days=1)

        total = self._statistics_bucket()
        models = {}
        sessions = {}
        for row, day in data_rows:
            if day not in days:
                continue
            model_id = (
                row["model"]
                if isinstance(row["model"], str) and row["model"] else None
            )
            model_key = model_id or ""
            session_id = (
                row["session_id"] if isinstance(row["session_id"], str) else None
            )
            session_key = session_id or ""
            model_bucket = models.setdefault(
                model_key, self._statistics_bucket(),
            )
            session_bucket = sessions.setdefault(
                session_key, self._statistics_bucket(),
            )
            for bucket in (total, days[day], model_bucket, session_bucket):
                self._add_statistics_row(bucket, row)

        token_columns = set()
        for name, column in (
            ("input", "input_tokens"),
            ("output", "output_tokens"),
            ("cache_read", "cache_read_tokens"),
            ("cache_write", "cache_write_tokens"),
        ):
            if column in columns:
                token_columns.add(name)

        source_incomplete = invalid_timestamps > 0
        formatted_days = []
        for day, bucket in days.items():
            formatted_days.append({
                "date": day,
                **self._statistics_totals(
                    bucket, token_columns, source_incomplete,
                ),
            })
        formatted_models = []
        for model_id, bucket in models.items():
            formatted_models.append({
                "model": model_id or None,
                **self._statistics_totals(
                    bucket, token_columns, source_incomplete,
                ),
            })
        formatted_models.sort(key=lambda item: (
            item["credits"] is None,
            -Decimal(item["credits"] or "0"),
            item["model"] or "",
        ))
        formatted_sessions = []
        for session_id, bucket in sessions.items():
            formatted_sessions.append({
                "session_id": session_id or None,
                **self._statistics_totals(
                    bucket, token_columns, source_incomplete,
                ),
            })
        formatted_sessions.sort(key=lambda item: (
            item["credits"] is None,
            -Decimal(item["credits"] or "0"),
            item["session_id"] or "",
        ))

        return {
            "source": "session-store.db / assistant_usage_events",
            "scope": localized_message("stats.local.scope"),
            "unit": "AI Credits (nano-AIU / 1.000.000.000)",
            "timezone": getattr(tz, "key", str(tz)),
            "period": {
                "month": month,
                "start": start.isoformat(),
                "end_exclusive": next_month.isoformat(),
            },
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "coverage": {
                "status": "parziale",
                "message": localized_message("stats.local.coverage.message"),
                "invalid_timestamps": invalid_timestamps,
            },
            "total": self._statistics_totals(
                total, token_columns, source_incomplete,
            ),
            "days": formatted_days,
            "models": formatted_models,
            "sessions": formatted_sessions,
            "events": len(data_rows),
        }

    def local_statistics(self, month, force_refresh=False):
        tz = self.statistics_timezone()
        month = self.validate_statistics_month(month, tz)
        now = self.monotonic()
        with self._statistics_cache_lock:
            for key, cached in list(self._statistics_cache.items()):
                if now - cached[0] >= self.cache_ttl:
                    del self._statistics_cache[key]
            if force_refresh:
                self._statistics_cache.pop(month, None)
            cached = self._statistics_cache.get(month)
            if cached:
                return cached[1], True
            statistics = self._load_local_statistics(month, tz)
            self._statistics_cache[month] = (now, statistics)
            while len(self._statistics_cache) > 12:
                del self._statistics_cache[next(iter(self._statistics_cache))]
            return statistics, False

    def local_statistics_response(self, month, page, page_size, refresh):
        try:
            page = int(page)
            page_size = int(page_size)
        except (TypeError, ValueError):
            return {
                "error": localized_message("api.statistics.invalidPagination"),
            }, 400
        if page < 1 or page_size < 1 or page_size > 50:
            return {
                "error": localized_message("api.statistics.invalidPagination"),
            }, 400
        if refresh not in {"0", "1"}:
            return {
                "error": localized_message("api.statistics.invalidRefresh"),
            }, 400
        try:
            statistics, cached = self.local_statistics(
                month, force_refresh=refresh == "1",
            )
        except StatisticsRequestError as exc:
            return {"error": localized_message(exc.key)}, 400
        except ValueError as exc:
            return {"error": str(exc)}, 400
        except StatisticsUnavailable as exc:
            self.logger.warning("Statistiche locali non disponibili: %s", exc)
            return {
                "error": str(exc),
                "status": "non_disponibile",
            }, 503
        except RuntimeError as exc:
            if isinstance(exc, LocalizedError):
                return {"error": exc.message, "status": "non_disponibile"}, 503
            self.logger.exception("Statistiche locali non leggibili")
            return {"error": localized_message("api.statistics.localUnavailable")}, 503
        except (OSError, sqlite3.Error, ImportError):
            self.logger.exception("Statistiche locali non leggibili")
            return {
                "error": localized_message("api.statistics.localUnavailable"),
            }, 503
        start = (page - 1) * page_size
        total_sessions = len(statistics["sessions"])
        return {
            **statistics,
            "sessions": statistics["sessions"][start:start + page_size],
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total": total_sessions,
                "pages": (total_sessions + page_size - 1) // page_size,
            },
            "cached": cached,
        }, 200

    def account_statistics_response(self):
        error = self.sdk_availability_error()
        if error:
            return {
                "error": localized_message(
                    "api.statistics.sdkUnavailable", {"detail": error},
                ),
            }, 503
        try:
            module = self.provider_registry.module("copilot")
            if module is None:
                return {
                    "error": localized_message("api.statistics.copilotUnavailable"),
                }, 503
            result = self.run_sdk_operation(
                module.account_statistics, timeout=30,
            )
        except (TimeoutError, concurrent.futures.TimeoutError):
            self.logger.warning("Timeout leggendo la quota account SDK")
            return {
                "error": localized_message("api.statistics.accountTimeout"),
            }, 504
        except Exception:
            self.logger.exception("Quota account SDK non disponibile")
            return {
                "error": localized_message("api.statistics.accountUnavailable"),
            }, 503
        return result, 200

    def codex_account_statistics_response(self):
        try:
            module = self.provider_registry.module("codex")
            if module is None:
                return {
                    "error": localized_message("api.statistics.codexUnavailable"),
                }, 503
            result = module.account_usage()
        except TimeoutError:
            return {
                "error": localized_message("api.statistics.codexTimeout"),
            }, 504
        except Exception:
            self.logger.exception("Uso account Codex non disponibile")
            return {
                "error": localized_message("api.statistics.codexAccountUnavailable"),
            }, 503
        return result, 200

    def session_statistics_response(self, session_id):
        if not self.valid_session_id(session_id):
            return {
                "error": localized_message("api.statistics.invalidSessionId"),
            }, 400
        error = self.sdk_availability_error()
        if error:
            return {
                "error": localized_message(
                    "api.statistics.sdkUnavailable", {"detail": error},
                ),
            }, 503
        try:
            module = self.provider_registry.module("copilot")
            if module is None:
                return {
                    "error": localized_message("api.statistics.copilotUnavailable"),
                }, 503
            result = self.run_sdk_operation(
                lambda: module.session_statistics(session_id),
                timeout=35,
            )
        except self.session_statistics_busy as exc:
            return {
                "error": exc.message if isinstance(exc, LocalizedError) else str(exc),
            }, 409
        except (TimeoutError, concurrent.futures.TimeoutError):
            self.logger.warning("Timeout leggendo le statistiche SDK di una sessione")
            return {
                "error": localized_message("api.statistics.sessionTimeout"),
            }, 504
        except Exception:
            self.logger.exception("Statistiche SDK della sessione non leggibili")
            return {
                "error": localized_message("api.statistics.sessionUnavailable"),
            }, 503
        return result, 200

    def model_statistics_response(self, refresh):
        if refresh not in {"0", "1"}:
            return {
                "error": localized_message("api.statistics.invalidRefresh"),
            }, 400
        error = self.sdk_availability_error()
        if error:
            return {
                "error": localized_message(
                    "api.statistics.sdkUnavailable", {"detail": error},
                ),
            }, 503
        try:
            module = self.provider_registry.module("copilot")
            if module is None:
                return {
                    "error": localized_message("api.statistics.copilotUnavailable"),
                }, 503
            result, cache_hit = self.cached_model_catalog(
                refresh == "1",
                lambda: self.run_sdk_operation(
                    module.model_prices, timeout=30,
                ),
            )
        except (TimeoutError, concurrent.futures.TimeoutError):
            self.logger.warning("Timeout caricando i prezzi del catalogo SDK")
            return {
                "error": localized_message("api.statistics.pricesTimeout"),
            }, 504
        except Exception:
            self.logger.exception("Prezzi del catalogo SDK non disponibili")
            return {
                "error": localized_message("api.statistics.pricesUnavailable"),
            }, 503
        return {**result, "cached": cache_hit}, 200

    def capture_rewind_usage_exclusions(self, session_id, boundary_timestamp):
        module = self.provider_registry.module("copilot")
        if module is None:
            raise RuntimeError("modulo Copilot non disponibile per i consumi")
        return module.capture_rewind_usage_exclusions(
            session_id, boundary_timestamp,
        )

    def attach_message_usage(self, session_id, messages):
        module = self.provider_registry.module("copilot")
        if module is None:
            raise RuntimeError("modulo Copilot non disponibile per i consumi")
        module.attach_message_usage(session_id, messages)

    @staticmethod
    def latest_message_usage(messages):
        latest_user_index = next(
            (index for index in range(len(messages) - 1, -1, -1)
             if messages[index]["role"] == "user"),
            -1,
        )
        for index in range(len(messages) - 1, -1, -1):
            if messages[index]["role"] == "bot":
                return (
                    messages[index].get("usage")
                    if index >= latest_user_index else None
                )
        return None

    def cached_model_catalog(self, refresh, load_catalog):
        now = self.monotonic()
        with self._model_catalog_cache_lock:
            cached = self._model_catalog_cache.get("models")
            if refresh:
                cached = None
                self._model_catalog_cache.pop("models", None)
            cache_hit = bool(cached and now - cached[0] < self.cache_ttl)
            if cache_hit:
                result = cached[1]
            else:
                result = load_catalog()
                self._model_catalog_cache["models"] = (now, result)
        return result, cache_hit
