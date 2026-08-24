# Somaseer — Team Tensor Starter App

A rule-based (no ML) public-health surveillance app disguised as a personal
health companion. Built with Flask + SQLite. See `team-tensor-spec.md`
(shared separately) for the full concept and architecture.

## What's included
- Consent-first onboarding
- Symptom check-in (WHO-style questionnaire) with rule-based scoring (`scoring.py`)
- Personal health score display
- Mock teleconsultation booking
- Monitoring dashboard: regional anomaly detection (z-score) + proxy
  superspreader ranking (recency-weighted + entropy), computed on a
  synthetic contact network seeded per user
- `/api/health` health-check endpoint

## Run locally
```bash
pip install -r requirements.txt
python app.py
```
Visit http://localhost:5000

## What I did NOT build (intentionally, per the prototype scope)
- Real Bluetooth/GPS/RSSI contact scanning — `ContactEvent` uses synthetic
  data, per the "abstracted for prototype" plan
- Real camera PPG / cough-audio capture — this needs to be added client-side
  with JS (`getUserMedia` + `MediaRecorder`); the backend has no route for it
  yet. Wire it to POST captured features to a new `/check-in` field.
- Real video calling for teleconsultation — booking just confirms; no video
  integration
- User authentication — sessions are used loosely, no login/password
- Any charts on the monitoring page — currently a plain table

## Deployment (free)
See the walkthrough in chat.
