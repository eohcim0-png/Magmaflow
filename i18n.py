# ==============================================================================
# MAGMAFLOW - INTERNATIONALIZATION (i18n) & UI VERTALINGEN
# ==============================================================================
import json
import sys
from pathlib import Path
from typing import Dict, Optional

from locales import (
    DEFAULT_LANGUAGE,
    ENTRIES as _BASE_ENTRIES,
    EXTRA_ALIASES as _BASE_EXTRA_ALIASES,
    SUPPORTED_LANGUAGES as _BASE_SUPPORTED_LANGUAGES,
)

SUPPORTED_LANGUAGES: Dict[str, str] = dict(_BASE_SUPPORTED_LANGUAGES)
AVAILABLE_LANGUAGES: Dict[str, str] = SUPPORTED_LANGUAGES

_ENTRIES: Dict[str, Dict[str, str]] = {
    key: dict(vals) for key, vals in _BASE_ENTRIES.items()
}

_LANGUAGE_ALIASES: Dict[str, str] = {
    **{code: code for code in SUPPORTED_LANGUAGES},
    **{name.lower(): code for code, name in SUPPORTED_LANGUAGES.items()},
    **_BASE_EXTRA_ALIASES,
}


def _get_app_dir() -> Path:
    """Geeft de map van de executable (bij PyInstaller) of de projectmap terug."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def load_external_locales(locales_dir: Optional[Path] = None) -> list[str]:
    """
    Laadt optioneel extra taalbestanden (*.json) uit een `locales`-map naast de app.

    Ondersteunt twee JSON-indelingen:
    1. Enkele taal (bijv. `locales/pt.json`):
       {
         "code": "pt",
         "name": "Português",
         "aliases": ["portuguese", "portugees"],
         "entries": { "btn.save": "Guardar", ... }
       }
    2. Meerdere talen (hetzelfde formaat als voorheen `locales.json`):
       {
         "supported_languages": { "pt": "Português" },
         "extra_aliases": { "portugees": "pt" },
         "entries": { "btn.save": { "pt": "Guardar" } }
       }
    """
    target_dir = locales_dir or (_get_app_dir() / "locales")
    if not target_dir.is_dir():
        return []

    loaded_codes: list[str] = []

    for json_file in sorted(target_dir.glob("*.json")):
        try:
            with json_file.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                continue

            # Formaat 1: één taal per JSON-bestand (bestandsnaam is fallback voor code)
            if "entries" in data and ("name" in data or "code" in data):
                code = str(data.get("code") or json_file.stem).strip().lower()
                name = str(data.get("name") or code.upper()).strip()
                if not code:
                    continue

                SUPPORTED_LANGUAGES[code] = name
                _LANGUAGE_ALIASES[code] = code
                _LANGUAGE_ALIASES[name.lower()] = code
                for alias in data.get("aliases", []):
                    if isinstance(alias, str) and alias.strip():
                        _LANGUAGE_ALIASES[alias.strip().lower()] = code

                entries = data.get("entries", {})
                if isinstance(entries, dict):
                    for key, val in entries.items():
                        if isinstance(val, str):
                            _ENTRIES.setdefault(key, {})[code] = val

                if code not in loaded_codes:
                    loaded_codes.append(code)

            # Formaat 2: bundel met meerdere talen
            elif "supported_languages" in data or "entries" in data:
                for code, name in data.get("supported_languages", {}).items():
                    clean_code = str(code).strip().lower()
                    clean_name = str(name).strip()
                    if clean_code and clean_name:
                        SUPPORTED_LANGUAGES[clean_code] = clean_name
                        _LANGUAGE_ALIASES[clean_code] = clean_code
                        _LANGUAGE_ALIASES[clean_name.lower()] = clean_code
                        if clean_code not in loaded_codes:
                            loaded_codes.append(clean_code)

                for alias, code in data.get("extra_aliases", {}).items():
                    clean_alias = str(alias).strip().lower()
                    clean_code = str(code).strip().lower()
                    if clean_alias and clean_code in SUPPORTED_LANGUAGES:
                        _LANGUAGE_ALIASES[clean_alias] = clean_code

                for key, vals in data.get("entries", {}).items():
                    if isinstance(vals, dict):
                        target_entry = _ENTRIES.setdefault(key, {})
                        for code, text in vals.items():
                            clean_code = str(code).strip().lower()
                            if isinstance(text, str) and clean_code:
                                target_entry[clean_code] = text
                                if clean_code not in loaded_codes and clean_code in SUPPORTED_LANGUAGES:
                                    loaded_codes.append(clean_code)
        except Exception as exc:
            print(f"[i18n] Kon extern taalbestand '{json_file.name}' niet laden: {exc}")

    # Synchroniseer TRANSLATIONS voor backwards-compatibiliteit
    TRANSLATIONS.clear()
    TRANSLATIONS.update({
        lang: {key: vals[lang] for key, vals in _ENTRIES.items() if lang in vals}
        for lang in SUPPORTED_LANGUAGES
    })

    return loaded_codes


# Behoudt backwards-compatibiliteit voor code die TRANSLATIONS direct aanspreekt
TRANSLATIONS: Dict[str, Dict[str, str]] = {
    lang: {key: vals[lang] for key, vals in _ENTRIES.items() if lang in vals}
    for lang in SUPPORTED_LANGUAGES
}

# Laad automatisch eventuele externe JSON-talen uit `<app_map>/locales/*.json`
load_external_locales()

_CURRENT_LANGUAGE: str = DEFAULT_LANGUAGE


def normalize_language(lang: Optional[str]) -> str:
    """Zet een taalcode of weergavenaam om naar een geldige taalcode."""
    if not lang:
        return DEFAULT_LANGUAGE
    cleaned = str(lang).strip().lower()
    prefix = cleaned.split("-", 1)[0].split("_", 1)[0]
    return _LANGUAGE_ALIASES.get(cleaned) or _LANGUAGE_ALIASES.get(prefix, DEFAULT_LANGUAGE)


def set_language(lang: Optional[str]) -> str:
    """Stelt de actieve UI-taal in en geeft de genormaliseerde taalcode terug."""
    global _CURRENT_LANGUAGE
    _CURRENT_LANGUAGE = normalize_language(lang)
    return _CURRENT_LANGUAGE


def get_language() -> str:
    """Geeft de huidige actieve taalcode terug."""
    return _CURRENT_LANGUAGE


def get_language_display_name(lang: Optional[str] = None) -> str:
    """Geeft de leesbare naam terug voor een taalcode (standaard de actieve taal)."""
    code = normalize_language(lang or _CURRENT_LANGUAGE)
    return SUPPORTED_LANGUAGES.get(code, SUPPORTED_LANGUAGES[DEFAULT_LANGUAGE])


def get_available_language_names() -> list[str]:
    """Geeft alle beschikbare taalnamen terug voor dropdowns."""
    return list(SUPPORTED_LANGUAGES.values())


def t(key: str, default: Optional[str] = None, **kwargs) -> str:
    """Haalt de vertaalde string op voor `key` in de actieve taal."""
    vals = _ENTRIES.get(key, {})
    text = vals.get(_CURRENT_LANGUAGE) or vals.get(DEFAULT_LANGUAGE) or (default if default is not None else key)
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text


def get_direction_options() -> list[str]:
    """Geeft de gelokaliseerde flowrichtingen voor dropdowns terug."""
    return [t(f"direction.{d}") for d in ("td", "lr", "bt", "rl")]


def get_allowed_empty_click_keywords() -> tuple[str, ...]:
    """Trefwoorden in knoplabels die toegestaan zijn wanneer nog geen flowchart open is."""
    keys = (
        "sidebar.btn_new",
        "sidebar.btn_vault",
        "sidebar.btn_var",
        "sidebar.btn_change_vault",
        "sidebar.tip_var",
    )
    words = {"map", "folder"}
    for key in keys:
        for val in _ENTRIES.get(key, {}).values():
            for token in val.lower().split():
                clean = token.strip("+-⚙📁📂()[]{}:.,!?")
                if len(clean) >= 2:
                    words.add(clean)
    return tuple(words)


# ------------------------------------------------------------------------------
# Vertaling <-> canonieke sleutels (voor settings.json, theme.py & Mermaid comments)
# ------------------------------------------------------------------------------
_STYLE_TO_KEY = {
    "Stippellijn": "free_style.dashed",
    "Ononderbroken": "free_style.solid",
    "Punten": "free_style.dotted",
}

_COLOR_TO_KEY = {
    "Standaard": "color.default",
    "Grijs": "color.gray",
    "Blauw": "color.blue",
    "Groen": "color.green",
    "Oranje": "color.orange",
    "Rood": "color.red",
}


def _to_display(value: str, mapping: Dict[str, str]) -> str:
    key = mapping.get(value)
    return t(key, default=value) if key else value


def _to_canonical(value: str, mapping: Dict[str, str]) -> str:
    if value in mapping:
        return value
    needle = value.strip().lower()
    for canonical, key in mapping.items():
        if any(v.strip().lower() == needle for v in _ENTRIES.get(key, {}).values()):
            return canonical
    return value


def translate_free_line_style(canonical_style: str) -> str:
    return _to_display(canonical_style, _STYLE_TO_KEY)


def canonical_free_line_style(display_or_canonical: str) -> str:
    return _to_canonical(display_or_canonical, _STYLE_TO_KEY)


def translate_color_name(canonical_color: str) -> str:
    return _to_display(canonical_color, _COLOR_TO_KEY)


def canonical_color_name(display_or_canonical: str) -> str:
    return _to_canonical(display_or_canonical, _COLOR_TO_KEY)


def canonical_theme_name(theme_name: str) -> str:
    """Zet een gelokaliseerde themanaam (zoals 'Default') terug naar de sleutel in theme.py."""
    if not theme_name:
        return "Standaard"
    defaults = {v.strip().lower() for v in _ENTRIES.get("color.default", {}).values()}
    return "Standaard" if theme_name.strip().lower() in defaults else theme_name
