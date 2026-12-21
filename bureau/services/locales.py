"""Loading of language catalogs shared by backend and browser."""

import json
import re
from pathlib import Path


_PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
_LANGUAGE_TAG = re.compile(r"^[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*$")


class LocaleService:
    def __init__(self, core_directory, provider_directories=()):
        self.core_directory = Path(core_directory)
        self.provider_directories = tuple(
            Path(directory) for directory in provider_directories
        )

    @staticmethod
    def _read_json(path):
        def object_without_duplicates(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError(f"chiave catalogo duplicata: {key}")
                result[key] = value
            return result

        try:
            data = json.loads(
                path.read_text(encoding="utf-8"),
                object_pairs_hook=object_without_duplicates,
            )
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"catalogo lingua non leggibile: {path}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"catalogo lingua non valido: {path}")
        for key, value in data.items():
            if not isinstance(key, str) or not key or not (
                isinstance(value, str)
                or isinstance(value, dict)
                and set(value).issubset({"zero", "one", "two", "few", "many", "other"})
                and "other" in value
                and all(isinstance(item, str) for item in value.values())
            ):
                raise ValueError(f"voce catalogo non valida: {path}:{key}")
        return data

    def available_languages(self):
        if not self.core_directory.is_dir():
            return ()
        return tuple(sorted(
            path.stem.lower() for path in self.core_directory.glob("*.json")
            if path.is_file() and _LANGUAGE_TAG.fullmatch(path.stem)
        ))

    def canonical_language(self, language):
        if not isinstance(language, str) or not _LANGUAGE_TAG.fullmatch(language):
            return None
        requested = language.lower()
        available = self.available_languages()
        if requested in available:
            return requested
        base = requested.partition("-")[0]
        return base if base in available else None

    def accept_language(self, header):
        weighted = []
        explicit = set()
        if isinstance(header, str):
            for position, item in enumerate(header.split(",")):
                parts = item.strip().split(";")
                tag = parts[0].strip()
                quality = 1.0
                if len(parts) > 1:
                    match = re.fullmatch(r"\s*q=(0(?:\.\d{0,3})?|1(?:\.0{0,3})?)\s*", parts[1])
                    if not match:
                        continue
                    quality = float(match.group(1))
                if tag == "*":
                    if quality > 0:
                        weighted.append((quality, position, None))
                    continue
                language = self.canonical_language(tag)
                if language is not None:
                    explicit.add(language)
                    if quality > 0:
                        weighted.append((quality, position, language))
        weighted.sort(key=lambda item: (-item[0], item[1]))
        for _, _, language in weighted:
            if language:
                return language
            available = self.available_languages()
            fallback = self.canonical_language("en")
            for candidate in (fallback, *available):
                if candidate and candidate not in explicit:
                    return candidate
        return self.canonical_language("en") or next(
            iter(self.available_languages()), None,
        )

    def catalog(self, language):
        canonical = self.canonical_language(language)
        if canonical is None:
            raise ValueError("lingua non disponibile")
        catalog = {}
        paths = [self.core_directory / f"{canonical}.json"]
        paths.extend(
            directory / f"{canonical}.json" for directory in self.provider_directories
        )
        for path in paths:
            if not path.is_file():
                continue
            entries = self._read_json(path)
            collisions = catalog.keys() & entries.keys()
            if collisions:
                raise ValueError(
                    f"chiavi lingua duplicate in {path}: {', '.join(sorted(collisions))}"
                )
            catalog.update(entries)
        return catalog

    def translate(self, key, language, parameters=None):
        return self._translate(self.catalog(language), key, parameters)

    def translator(self, language):
        catalog = self.catalog(language)
        return lambda key, parameters=None: self._translate(catalog, key, parameters)

    @staticmethod
    def _translate(catalog, key, parameters=None):
        if key not in catalog:
            raise KeyError(f"chiave di traduzione mancante: {key}")
        value = catalog[key]
        if parameters is None:
            parameters = {}
        if not isinstance(parameters, dict):
            raise TypeError("parametri di traduzione non validi")
        if isinstance(value, dict):
            count = parameters.get("count")
            if isinstance(count, bool) or not isinstance(count, (int, float)):
                raise ValueError(f"plurale senza conteggio numerico: {key}")
            value = value.get("one", value["other"]) if count == 1 else value["other"]
        expected = set(_PLACEHOLDER.findall(value))
        if expected != set(parameters):
            raise ValueError(
                f"parametri di traduzione non corrispondenti per {key}: "
                f"attesi {sorted(expected)}, ricevuti {sorted(parameters)}"
            )
        return value.format_map(parameters)

    def instance_language(self, db, accept_language=None):
        row = db.execute(
            "SELECT value FROM bureau_settings WHERE key = 'language'"
        ).fetchone()
        if row:
            language = self.canonical_language(row["value"])
            if language is None:
                raise RuntimeError("lingua dell'istanza persistita non disponibile")
            return language
        return self.accept_language(accept_language)

    def service_language(self, db, *, release=False):
        row = db.execute(
            "SELECT value FROM bureau_settings WHERE key = 'service_language'"
        ).fetchone()
        if row:
            language = self.canonical_language(row["value"])
            if language is None:
                raise RuntimeError("lingua dei compiti di servizio non disponibile")
            return language
        return "en" if release else self.instance_language(db)

    def initialize_instance_language(self, db, accept_language=None):
        row = db.execute(
            "SELECT value FROM bureau_settings WHERE key = 'language'"
        ).fetchone()
        if row:
            selected = self.canonical_language(row["value"])
            if selected is None:
                raise RuntimeError("lingua dell'istanza persistita non disponibile")
            return selected
        language = self.accept_language(accept_language)
        if language is None:
            raise RuntimeError("nessun catalogo lingua disponibile")
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute(
                "INSERT OR IGNORE INTO bureau_settings (key, value) "
                "VALUES ('language', ?)", (language,),
            )
            row = db.execute(
                "SELECT value FROM bureau_settings WHERE key = 'language'"
            ).fetchone()
            selected = self.canonical_language(row["value"]) if row else None
            if selected is None:
                raise RuntimeError("lingua dell'istanza persistita non disponibile")
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return selected

    def set_instance_language(self, db, language):
        canonical = self.canonical_language(language)
        if canonical is None:
            return None
        db.execute(
            "INSERT INTO bureau_settings (key, value) VALUES ('language', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (canonical,),
        )
        db.commit()
        return canonical
