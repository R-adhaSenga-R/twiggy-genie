"""Cities, delivery areas and travel time."""

import math

ROAD_FACTOR = 1.3  # roads are longer than a straight line
SPEED_KMPH = 25.0
CENTRE = "City centre"

AREAS: dict[str, dict[str, tuple[float, float]]] = {
    "Bengaluru": {
        CENTRE: (12.968, 77.587),
        "Koramangala": (12.9352, 77.6245),
        "Indiranagar": (12.9784, 77.6408),
        "Jayanagar": (12.9308, 77.5838),
        "Hebbal": (13.0358, 77.5970),
    },
    "Mumbai": {
        CENTRE: (19.059, 72.878),
        "Bandra West": (19.0596, 72.8295),
        "Andheri East": (19.1136, 72.8697),
        "Powai": (19.1176, 72.9060),
        "Dadar": (19.0178, 72.8478),
    },
    "Delhi": {
        CENTRE: (28.622, 77.215),
        "Connaught Place": (28.6315, 77.2167),
        "Hauz Khas": (28.5494, 77.2001),
        "Karol Bagh": (28.6519, 77.1909),
        "Saket": (28.5245, 77.2066),
    },
    "Hyderabad": {
        CENTRE: (17.389, 78.480),
        "Banjara Hills": (17.4126, 78.4482),
        "Gachibowli": (17.4401, 78.3489),
        "Begumpet": (17.4447, 78.4664),
        "Charminar": (17.3616, 78.4747),
    },
    "Chennai": {
        CENTRE: (13.069, 80.275),
        "T Nagar": (13.0418, 80.2341),
        "Adyar": (13.0012, 80.2565),
        "Anna Nagar": (13.0850, 80.2101),
        "Mylapore": (13.0368, 80.2676),
    },
    "Pune": {
        CENTRE: (18.512, 73.874),
        "Koregaon Park": (18.5362, 73.8940),
        "Kothrud": (18.5074, 73.8077),
        "Viman Nagar": (18.5679, 73.9143),
        "Shivajinagar": (18.5308, 73.8475),
    },
}
_CITY_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi",
                 "madras": "Chennai", "poona": "Pune"}  # fmt: skip


def normalise_city(value: str) -> str:
    key = value.strip().lower()
    for city in AREAS:
        if city.lower() == key:
            return city
    if key in _CITY_ALIASES:
        return _CITY_ALIASES[key]
    raise ValueError(f"city must be one of: {', '.join(AREAS)}")


def locate(city: str, area: str) -> tuple[float, float]:
    if area not in AREAS[city]:
        raise ValueError(f"area in {city} must be one of: {', '.join(AREAS[city])}")
    return AREAS[city][area]


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line (haversine) distance."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(a))


def travel_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    km = distance_km(lat1, lng1, lat2, lng2) * ROAD_FACTOR
    return max(1, math.ceil(km / SPEED_KMPH * 60))
