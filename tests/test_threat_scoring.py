"""Unit tests for the scoring code. No server, database or network needed."""

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("SECRET_KEY", "unit-tests-only-not-a-real-secret-key")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ml.phishing_model import phishing_model
from app.ml.risk_engine import risk_engine
from app.ml.url_detector import URLDetector


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("Your KYC will expire today, update now", "kyc_scam"),
        ("Congratulations! You have won a lottery", "lottery_scam"),
        ("Your UPI is blocked, verify immediately", "financial_fraud"),
        ("Click here http://192.0.2.7/x", "malicious_link"),
        ("Lunch at one? The report is attached.", "safe"),
    ],
)
def test_message_labels(text, label):
    assert phishing_model.classify(text)[0] == label


def test_safe_message_scores_zero():
    assert phishing_model.classify("See you at the standup tomorrow") == ("safe", 0.0, 0.0)


def test_more_matches_never_lower_the_score():
    one = phishing_model.classify("Act now")[1]
    three = phishing_model.classify("Act now, dear customer, confirm your OTP")[1]
    assert 0 < one < three <= 98


def test_urls_are_extracted_and_scored():
    detector = URLDetector()
    urls, score, reasons = detector.analyze_all("see https://bit.ly/abc today")
    assert urls == ["https://bit.ly/abc"]
    assert score == 30.0
    assert reasons == ["URL shortener detected (bit.ly)"]
    assert detector.analyze_all("no links here") == ([], 0.0, [])
    assert detector.analyze_url("https://example.com/docs").heuristic_score == 0.0
    assert detector.analyze_url("http://192.0.2.7/").heuristic_score == 20.0


def test_keywords_in_the_path_count():
    # The path used to be cut off, so /login was never seen.
    urls, score, _ = URLDetector().analyze_all("Go to https://example.com/login?u=1.")
    assert urls == ["https://example.com/login?u=1"]
    assert score == 15.0


def _risk(label="safe", **scores):
    values = {"nlp_score": 0, "behavior_score": 0, "url_score": 0, "reputation_score": 0}
    return risk_engine.compute(
        **{**values, **scores},
        nlp_label=label,
        nlp_confidence=1.0,
        behavior_reasons=[],
        url_reasons=[],
    )


def test_risk_stays_on_the_one_to_ten_scale():
    low = _risk()
    high = _risk("credential_theft", nlp_score=100, behavior_score=100, url_score=100, reputation_score=100)
    assert (low.risk_score, low.threat_level, low.threat_detected) == (1.0, "LOW", False)
    assert (high.risk_score, high.threat_level, high.threat_detected) == (10.0, "CRITICAL", True)


def test_one_dangerous_signal_is_not_averaged_away():
    # A plain weighted mean of a single 100 would be at most 3.5.
    assert _risk(url_score=100).risk_score == 7.0


def test_threat_label_sets_a_minimum_risk():
    assert _risk("credential_theft").risk_score == 7.0


def test_disposable_sender_has_worse_reputation():
    assert risk_engine.compute_reputation_score("123456@mailinator.com") == 80.0
    assert risk_engine.compute_reputation_score("asha@example.com") == 0.0
