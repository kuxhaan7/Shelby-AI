"""Address lookup through the Google Geocoding API.

A Geocoder turns a street address into a standard form plus coordinates. The coordinates let
the comp checks compute real distances instead of trusting typed ones. Nothing here is
required to run KushEstates: without GOOGLE_MAPS_API_KEY the validate route answers 503.
"""

import math
import os
from dataclasses import dataclass
from typing import Protocol

import httpx

GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
AUTOCOMPLETE_URL = "https://places.googleapis.com/v1/places:autocomplete"
MAX_SUGGESTIONS = 5
_EARTH_RADIUS_MI = 3958.8


class GeocodeError(RuntimeError):
    """The geocoding service refused or failed (bad key, API not enabled, quota, network)."""


@dataclass(frozen=True)
class Place:
    formatted: str
    lat: float
    lng: float
    # Google's location_type is ROOFTOP or RANGE_INTERPOLATED for a street address; anything
    # else (GEOMETRIC_CENTER, APPROXIMATE) is a street, a town or a guess.
    precise: bool
    # Google matched only part of the input (often a typo or a missing unit).
    partial: bool


class Geocoder(Protocol):
    def geocode(self, address: str) -> Place | None:
        """The place for an address, or None when it is not found. Raises GeocodeError."""

    def suggest(self, text: str) -> list[str]:
        """Street addresses that complete what has been typed, best first. Raises GeocodeError."""


class GoogleGeocoder:
    def __init__(self, api_key: str, client: httpx.Client | None = None):
        self._key = api_key
        self._client = client or httpx.Client(timeout=10)

    @classmethod
    def from_env(cls) -> "GoogleGeocoder | None":
        # A byte-order mark in a secret (PowerShell adds one when piping text) breaks the header.
        key = os.getenv("GOOGLE_MAPS_API_KEY", "").replace("﻿", "").strip()
        # Terraform fills every unset Secret Manager slot with REPLACE_ME; that means "not set".
        return cls(key) if key and key != "REPLACE_ME" else None

    def suggest(self, text: str) -> list[str]:
        try:
            response = self._client.post(
                AUTOCOMPLETE_URL,
                headers={"X-Goog-Api-Key": self._key},
                json={
                    "input": text,
                    "includedRegionCodes": ["us"],
                    "includedPrimaryTypes": ["street_address", "premise", "subpremise"],
                },
            )
            body = response.json()
        except (httpx.HTTPError, ValueError, UnicodeError) as exc:
            # Name the failure, never the request: it carries the key.
            raise GeocodeError(f"Address suggestions failed ({type(exc).__name__})") from None
        if response.status_code != 200:
            message = (body.get("error") or {}).get("message", "") if isinstance(body, dict) else ""
            raise GeocodeError(f"Address suggestions refused: HTTP {response.status_code} {message}".strip())
        found = (s.get("placePrediction", {}).get("text", {}).get("text") for s in body.get("suggestions", []))
        return [t for t in found if t][:MAX_SUGGESTIONS]

    def geocode(self, address: str) -> Place | None:
        try:
            response = self._client.get(
                GEOCODE_URL, params={"address": address, "components": "country:US", "key": self._key},
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError, UnicodeError) as exc:
            # Never include the request URL: it carries the key.
            raise GeocodeError(f"Geocoding request failed ({type(exc).__name__})") from None
        status = body.get("status")
        if status == "ZERO_RESULTS":
            return None
        if status != "OK":
            raise GeocodeError(f"Geocoding refused: {status} {body.get('error_message', '')}".strip())
        top = body["results"][0]
        where = top["geometry"]
        return Place(
            formatted=top["formatted_address"],
            lat=where["location"]["lat"],
            lng=where["location"]["lng"],
            precise=where.get("location_type") in ("ROOFTOP", "RANGE_INTERPOLATED"),
            partial=bool(top.get("partial_match")),
        )


def distance_mi(a: Place, b: Place) -> float:
    """Great-circle distance in miles."""
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dlat, dlng = p2 - p1, math.radians(b.lng - a.lng)
    h = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlng / 2) ** 2
    return 2 * _EARTH_RADIUS_MI * math.asin(math.sqrt(h))
