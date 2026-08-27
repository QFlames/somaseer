import os
import random
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from flask_sqlalchemy import SQLAlchemy
from scoring import (
    compute_symptom_score, risk_label, score_breakdown,
    recency_weighted_score, contact_entropy, superspreader_score,
    anomaly_zscore,
)

basedir = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-key-change-this"
_db_url = os.environ.get(
    "DATABASE_URL", "sqlite:///" + os.path.join(basedir, "pulsepoint.sqlite3")
)
# Supabase/most providers give a plain "postgresql://" URL, which makes
# SQLAlchemy default to the psycopg2 driver. We're using psycopg (v3)
# instead, so rewrite the URL to say so explicitly.
if _db_url.startswith("postgresql://") or _db_url.startswith("postgres://"):
    _db_url = _db_url.replace("postgresql://", "postgresql+psycopg://", 1)
    _db_url = _db_url.replace("postgres://", "postgresql+psycopg://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = _db_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

# ---------------- Models ----------------

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120))
    region = db.Column(db.String(120))
    is_demo = db.Column(db.Boolean, default=False)
    consented_at = db.Column(db.DateTime, default=datetime.utcnow)

class CheckIn(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    fever = db.Column(db.Boolean, default=False)
    cough = db.Column(db.Boolean, default=False)
    sneezing = db.Column(db.Boolean, default=False)
    fatigue = db.Column(db.Boolean, default=False)
    shortness_of_breath = db.Column(db.Boolean, default=False)
    sore_throat = db.Column(db.Boolean, default=False)
    body_aches = db.Column(db.Boolean, default=False)
    cough_events = db.Column(db.Integer, default=0)  # from mic-based rule detection
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ContactEvent(db.Model):
    # Synthetic/placeholder table — real Bluetooth/GPS/RSSI ingestion
    # is abstracted for the prototype, per project spec.
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    contact_ref = db.Column(db.String(80))  # id of the other person contacted
    days_ago = db.Column(db.Float)

class RiskScore(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    symptom_score = db.Column(db.Integer)
    label = db.Column(db.String(20))
    superspreader_score = db.Column(db.Float, default=0.0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


def seed_synthetic_contacts(user_id):
    """Creates a plausible synthetic contact network for demo purposes."""
    if ContactEvent.query.filter_by(user_id=user_id).first():
        return
    for i in range(random.randint(4, 14)):
        event = ContactEvent(
            user_id=user_id,
            contact_ref=f"contact_{random.randint(1,50)}",
            days_ago=round(random.uniform(0, 13), 1),
        )
        db.session.add(event)
    db.session.commit()


def finalize_demo_score(user, responses, mic_cough_events=0):
    """
    Mirrors the real check-in scoring path exactly (same functions,
    same math) so demo scenarios stay consistent with real check-ins —
    nothing here is a separate or simplified calculation.
    """
    checkin = CheckIn(user_id=user.id, cough_events=mic_cough_events, **responses)
    db.session.add(checkin)
    db.session.flush()

    score = compute_symptom_score(responses, mic_cough_events=mic_cough_events)
    label = risk_label(score)

    contacts = ContactEvent.query.filter_by(user_id=user.id).all()
    days_list = [c.days_ago for c in contacts]
    contact_counts = {}
    for c in contacts:
        contact_counts[c.contact_ref] = contact_counts.get(c.contact_ref, 0) + 1
    recency = recency_weighted_score(days_list) if days_list else 0.0
    entropy = contact_entropy(contact_counts) if contact_counts else 0.0
    sscore = superspreader_score(recency, entropy)

    db.session.add(RiskScore(user_id=user.id, symptom_score=score,
                              label=label, superspreader_score=sscore))


DEMO_SCENARIOS = {
    "respiratory": "Respiratory signal increase",
    "outbreak": "Localised outbreak signal",
    "contact": "High contact activity",
}


def run_demo_scenario(kind):
    if kind == "respiratory":
        region = "Ikeja (demo)"
        for i in range(5):
            u = User(name=f"Demo Resident {i+1}", region=region, is_demo=True)
            db.session.add(u)
            db.session.flush()
            for _ in range(random.randint(2, 5)):
                db.session.add(ContactEvent(user_id=u.id,
                                             contact_ref=f"demo_contact_{random.randint(1,20)}",
                                             days_ago=round(random.uniform(0, 5), 1)))
            responses = {"fever": True, "cough": True, "shortness_of_breath": True,
                         "sneezing": False, "fatigue": True, "sore_throat": False,
                         "body_aches": False}
            finalize_demo_score(u, responses, mic_cough_events=3)

    elif kind == "outbreak":
        region = "Yaba (demo)"
        cluster_ids = [f"demo_cluster_{i}" for i in range(6)]
        for i in range(6):
            u = User(name=f"Demo Resident {i+1}", region=region, is_demo=True)
            db.session.add(u)
            db.session.flush()
            for _ in range(random.randint(3, 7)):
                db.session.add(ContactEvent(user_id=u.id,
                                             contact_ref=random.choice(cluster_ids),
                                             days_ago=round(random.uniform(0, 4), 1)))
            responses = {"fever": random.random() < 0.7, "cough": random.random() < 0.6,
                         "sneezing": random.random() < 0.4, "fatigue": True,
                         "shortness_of_breath": random.random() < 0.3,
                         "sore_throat": random.random() < 0.3, "body_aches": False}
            finalize_demo_score(u, responses)

    elif kind == "contact":
        region = "Surulere (demo)"
        for i in range(2):
            u = User(name=f"Demo High-Contact Person {i+1}", region=region, is_demo=True)
            db.session.add(u)
            db.session.flush()
            for _ in range(random.randint(15, 25)):
                db.session.add(ContactEvent(user_id=u.id,
                                             contact_ref=f"demo_contact_{random.randint(1,60)}",
                                             days_ago=round(random.uniform(0, 2), 1)))
            responses = {"fever": False, "cough": False, "sneezing": True,
                         "fatigue": False, "shortness_of_breath": False,
                         "sore_throat": False, "body_aches": False}
            finalize_demo_score(u, responses)

    db.session.commit()


# ---------------- Routes: User Interactive End ----------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/onboarding", methods=["GET", "POST"])
def onboarding():
    if request.method == "POST":
        name = request.form.get("name", "").strip() or "Anonymous"
        region = request.form.get("region", "").strip() or "Unknown"
        user = User(name=name, region=region)
        db.session.add(user)
        db.session.commit()
        seed_synthetic_contacts(user.id)
        session["user_id"] = user.id
        return redirect(url_for("ble_scan"))
    return render_template("onboarding.html")


@app.route("/ble-scan", methods=["GET", "POST"])
def ble_scan():
    if "user_id" not in session:
        return redirect(url_for("onboarding"))
    if request.method == "POST":
        # Real ambient BLE scanning isn't available to a browser app (iOS/Android
        # block it, as covered earlier) — this simulates a fresh proximity scan
        # by generating new synthetic contact events for the demo/prototype.
        detected = []
        for i in range(random.randint(2, 6)):
            ref = f"contact_{random.randint(1,50)}"
            rssi = random.randint(-90, -40)
            event = ContactEvent(user_id=session["user_id"], contact_ref=ref, days_ago=0)
            db.session.add(event)
            detected.append({"ref": ref, "rssi": rssi})
        db.session.commit()
        return render_template("ble_scan.html", detected=detected, scanned=True)
    return render_template("ble_scan.html", scanned=False)


@app.route("/check-in", methods=["GET", "POST"])
def check_in():
    if "user_id" not in session:
        return redirect(url_for("onboarding"))

    if request.method == "POST":
        responses = {
            "fever": bool(request.form.get("fever")),
            "cough": bool(request.form.get("cough")),
            "sneezing": bool(request.form.get("sneezing")),
            "fatigue": bool(request.form.get("fatigue")),
            "shortness_of_breath": bool(request.form.get("shortness_of_breath")),
            "sore_throat": bool(request.form.get("sore_throat")),
            "body_aches": bool(request.form.get("body_aches")),
        }
        checkin = CheckIn(user_id=session["user_id"], **responses)
        db.session.add(checkin)
        db.session.commit()
        session["last_checkin_id"] = checkin.id
        return redirect(url_for("cough_listen"))

    return render_template("check_in.html")


@app.route("/cough-listen", methods=["GET", "POST"])
def cough_listen():
    if "user_id" not in session:
        return redirect(url_for("onboarding"))
    if request.method == "POST":
        count = int(request.form.get("cough_count", 0))
        checkin_id = session.get("last_checkin_id")
        checkin = CheckIn.query.get(checkin_id) if checkin_id else None
        if checkin:
            checkin.cough_events = count
            db.session.commit()

            responses = {
                "fever": checkin.fever, "cough": checkin.cough,
                "sneezing": checkin.sneezing, "fatigue": checkin.fatigue,
                "shortness_of_breath": checkin.shortness_of_breath,
                "sore_throat": checkin.sore_throat, "body_aches": checkin.body_aches,
            }
            score = compute_symptom_score(responses, mic_cough_events=count)
            label = risk_label(score)

            contacts = ContactEvent.query.filter_by(user_id=session["user_id"]).all()
            days_list = [c.days_ago for c in contacts]
            contact_counts = {}
            for c in contacts:
                contact_counts[c.contact_ref] = contact_counts.get(c.contact_ref, 0) + 1
            recency = recency_weighted_score(days_list) if days_list else 0.0
            entropy = contact_entropy(contact_counts) if contact_counts else 0.0
            sscore = superspreader_score(recency, entropy)

            risk = RiskScore(user_id=session["user_id"], symptom_score=score,
                              label=label, superspreader_score=sscore)
            db.session.add(risk)
            db.session.commit()
        return redirect(url_for("analyzing"))
    return render_template("cough_listen.html")


@app.route("/analyzing")
def analyzing():
    if "user_id" not in session:
        return redirect(url_for("onboarding"))
    return render_template("analyzing.html")


@app.route("/health-score")
def health_score():
    if "user_id" not in session:
        return redirect(url_for("onboarding"))
    latest = (RiskScore.query
              .filter_by(user_id=session["user_id"])
              .order_by(RiskScore.created_at.desc())
              .first())
    show_teleconsult = latest is not None and latest.label in ("moderate", "high")

    breakdown = None
    if latest:
        last_checkin = (CheckIn.query
                         .filter_by(user_id=session["user_id"])
                         .order_by(CheckIn.created_at.desc())
                         .first())
        if last_checkin:
            responses = {
                "fever": last_checkin.fever, "cough": last_checkin.cough,
                "sneezing": last_checkin.sneezing, "fatigue": last_checkin.fatigue,
                "shortness_of_breath": last_checkin.shortness_of_breath,
                "sore_throat": last_checkin.sore_throat, "body_aches": last_checkin.body_aches,
            }
            breakdown = score_breakdown(responses, mic_cough_events=last_checkin.cough_events or 0)

    return render_template("health_score.html", risk=latest,
                            show_teleconsult=show_teleconsult, breakdown=breakdown)


@app.route("/history")
def history():
    if "user_id" not in session:
        return redirect(url_for("onboarding"))
    entries = (RiskScore.query
               .filter_by(user_id=session["user_id"])
               .order_by(RiskScore.created_at.desc())
               .all())
    return render_template("history.html", entries=entries)


@app.route("/book-teleconsult", methods=["GET", "POST"])
def book_teleconsult():
    if request.method == "POST":
        return render_template("book_teleconsult.html", booked=True)
    return render_template("book_teleconsult.html", booked=False)


# ---------------- Routes: Health Worker / Monitoring End ----------------

@app.route("/monitoring")
def monitoring():
    users = User.query.all()
    rows = []
    for u in users:
        latest = (RiskScore.query.filter_by(user_id=u.id)
                  .order_by(RiskScore.created_at.desc()).first())

        contacts = ContactEvent.query.filter_by(user_id=u.id).all()
        days_list = [c.days_ago for c in contacts]
        contact_counts = {}
        for c in contacts:
            contact_counts[c.contact_ref] = contact_counts.get(c.contact_ref, 0) + 1
        recency = recency_weighted_score(days_list) if days_list else 0.0
        entropy = contact_entropy(contact_counts) if contact_counts else 0.0

        reasons = []
        if recency > 5:
            reasons.append("High contact frequency")
        if any(d < 3 for d in days_list):
            reasons.append("Recent interactions (within 3 days)")
        if entropy > 2:
            reasons.append("High contact diversity")
        if latest and latest.label in ("moderate", "high"):
            reasons.append("Elevated health signals")

        rows.append({
            "name": u.name,
            "region": u.region,
            "is_demo": u.is_demo,
            "symptom_score": latest.symptom_score if latest else None,
            "label": latest.label if latest else "no check-in yet",
            "superspreader_score": latest.superspreader_score if latest else 0.0,
            "recency": round(recency, 2),
            "entropy": round(entropy, 2),
            "contact_count": len(contacts),
            "reasons": reasons,
        })

    # Regional anomaly check on flagged (moderate/high) check-in counts today
    today_flagged = RiskScore.query.filter(RiskScore.label.in_(["moderate", "high"])).count()
    # Synthetic baseline for demo purposes (replace with real trailing-window data later)
    baseline = [max(0, today_flagged + random.randint(-3, 3)) for _ in range(14)]
    z, is_anomaly = anomaly_zscore(today_flagged, baseline)

    top_spreaders = sorted(rows, key=lambda r: r["superspreader_score"], reverse=True)[:5]
    has_demo_data = any(r["is_demo"] for r in rows)

    return render_template("monitoring.html", rows=rows, z_score=z,
                            is_anomaly=is_anomaly, today_flagged=today_flagged,
                            top_spreaders=top_spreaders, has_demo_data=has_demo_data,
                            demo_scenarios=DEMO_SCENARIOS)


@app.route("/demo/<kind>", methods=["POST"])
def demo_scenario(kind):
    if kind not in DEMO_SCENARIOS:
        return redirect(url_for("monitoring"))
    run_demo_scenario(kind)
    return redirect(url_for("monitoring"))


@app.route("/demo/reset", methods=["POST"])
def demo_reset():
    demo_ids = [u.id for u in User.query.filter_by(is_demo=True).all()]
    if demo_ids:
        CheckIn.query.filter(CheckIn.user_id.in_(demo_ids)).delete(synchronize_session=False)
        ContactEvent.query.filter(ContactEvent.user_id.in_(demo_ids)).delete(synchronize_session=False)
        RiskScore.query.filter(RiskScore.user_id.in_(demo_ids)).delete(synchronize_session=False)
        User.query.filter(User.id.in_(demo_ids)).delete(synchronize_session=False)
        db.session.commit()
    return redirect(url_for("monitoring"))


@app.route("/api/health")
def api_health():
    return jsonify({"status": "ok", "database": "pulsepoint.sqlite3"})


def ensure_column(table, column_def):
    """
    Non-destructive migration: adds a column to an existing table if it's
    missing, without dropping or recreating anything. Safe to call every
    startup — if the column already exists, the error is simply ignored.
    """
    try:
        with db.engine.begin() as conn:
            conn.execute(db.text(f'ALTER TABLE "{table}" ADD COLUMN {column_def}'))
    except Exception:
        pass  # column already exists, or table doesn't exist yet — fine either way


with app.app_context():
    db.create_all()
    ensure_column("user", "is_demo BOOLEAN DEFAULT FALSE")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
