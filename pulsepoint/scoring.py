"""
Rule-based and mathematical scoring for PulsePoint.
No machine learning is used anywhere in this file, by design.
"""
import math
from datetime import datetime

# --- Personal / symptom-based health score -----------------------------

SYMPTOM_WEIGHTS = {
    "fever": 25,
    "cough": 20,
    "sneezing": 10,
    "fatigue": 15,
    "shortness_of_breath": 30,
    "sore_throat": 10,
    "body_aches": 10,
}

def compute_symptom_score(responses: dict, mic_cough_events: int = 0) -> int:
    """
    responses: dict of symptom_name -> bool (True if user reports it)
    mic_cough_events: count of rule-detected cough/sneeze transients from
        the microphone check (optional; adds a small amount per event,
        capped, so it nudges the score rather than dominating it).
    Returns a 0-100 risk score. Higher = more concerning.
    Simple additive rule-based model, capped at 100.
    """
    score = 0
    for symptom, present in responses.items():
        if present and symptom in SYMPTOM_WEIGHTS:
            score += SYMPTOM_WEIGHTS[symptom]
    score += min(mic_cough_events * 5, 15)
    return min(score, 100)


def risk_label(score: int) -> str:
    if score < 20:
        return "low"
    if score < 50:
        return "monitor"
    if score < 75:
        return "moderate"
    return "high"


def score_breakdown(responses: dict, mic_cough_events: int = 0) -> dict:
    """
    Exposes exactly what compute_symptom_score already does internally,
    broken out signal by signal, so the result can be explained rather
    than just displayed as a single number.
    """
    contributions = []
    for symptom, weight in SYMPTOM_WEIGHTS.items():
        active = bool(responses.get(symptom, False))
        contributions.append({
            "label": symptom.replace("_", " ").capitalize(),
            "weight": weight,
            "active": active,
            "points": weight if active else 0,
        })

    mic_points = min(mic_cough_events * 5, 15)
    contributions.append({
        "label": "Cough/sneeze pattern picked up by microphone",
        "weight": 15,
        "active": mic_cough_events > 0,
        "points": mic_points,
    })

    concerning = [c for c in contributions if c["active"]]
    reassuring = [c for c in contributions if not c["active"]]
    return {"concerning": concerning, "reassuring": reassuring}


# --- Proxy superspreader scoring (recency + entropy) --------------------

def recency_weighted_score(contact_days_ago: list, decay: float = 0.1) -> float:
    """
    contact_days_ago: list of ints/floats, how many days ago each contact event happened.
    Recent contacts count more than old ones (exponential decay).
    """
    return sum(math.exp(-decay * t) for t in contact_days_ago)


def contact_entropy(contact_counts_by_person: dict) -> float:
    """
    contact_counts_by_person: dict of contact_id -> number of contact events with them.
    Shannon entropy of the contact distribution. High entropy = many diverse,
    spread-out contacts (superspreader-like). Low entropy = a few repeated
    close contacts (e.g. household).
    """
    total = sum(contact_counts_by_person.values())
    if total == 0:
        return 0.0
    entropy = 0.0
    for count in contact_counts_by_person.values():
        p = count / total
        if p > 0:
            entropy -= p * math.log2(p)
    return entropy


def superspreader_score(recency_score: float, entropy: float,
                         max_recency: float = 10.0, max_entropy: float = 5.0,
                         w1: float = 0.6, w2: float = 0.4) -> float:
    """
    Combines recency-weighted contact frequency and entropy into one
    normalized 0-1 composite score. max_recency/max_entropy are rough
    normalization ceilings you can tune once you see real data ranges.
    """
    norm_recency = min(recency_score / max_recency, 1.0)
    norm_entropy = min(entropy / max_entropy, 1.0)
    return round(w1 * norm_recency + w2 * norm_entropy, 3)


# --- Regional anomaly detection (z-score) --------------------------------

def anomaly_zscore(today_count: int, baseline_counts: list, k: float = 2.0):
    """
    baseline_counts: list of daily flagged-checkin counts over a trailing window.
    Returns (z_score, is_anomaly).
    """
    if len(baseline_counts) < 2:
        return 0.0, False
    mean = sum(baseline_counts) / len(baseline_counts)
    variance = sum((x - mean) ** 2 for x in baseline_counts) / len(baseline_counts)
    std_dev = math.sqrt(variance)
    if std_dev == 0:
        return 0.0, today_count > mean
    z = (today_count - mean) / std_dev
    return round(z, 2), z > k
