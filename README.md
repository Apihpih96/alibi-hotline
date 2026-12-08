# Alibi Hotline 📞🕵️

Call in as a murder suspect. Detective Frank Mulvaney grills you live. Interrupt him, lie to him, and he'll remember every word, catch your contradictions, and call you back with a verdict.

Built for the Twilio Voice AI Hackathon (Track 2: Voice-First NPC) with Twilio ConversationRelay and Google Gemini.

## How it works
- `/voice` answers the call with ConversationRelay (Twilio handles speech-to-text, text-to-speech, and barge-in).
- `/ws` streams the detective's lines from Gemini token by token for low latency.
- On interrupt, generation stops and he remembers where he was cut off.
- After each turn, a side call logs the suspect's claims and flags contradictions.
- Each phone number has a case file (`cases.json`), so calling back reopens your case.
- A minute after you hang up, an outbound call delivers the verdict: released, free for now, or charged.

## Run
```bash
pip install -r requirements.txt
cp .env.example .env   # fill in keys
python cli.py          # text-mode rehearsal, no call minutes (MOCK=1 needs no keys)
uvicorn app:app --port 8080
ngrok http 8080        # put the host in PUBLIC_HOST
```
Set your Twilio number's Voice webhook to `POST https://<PUBLIC_HOST>/voice`.

## Hosting on Render's free tier
Render's free instances sleep after 15 idle minutes, and a cold start (~50 s) is longer than Twilio will wait, and the disk is wiped on every restart. Two fixes are built in:
- **Keep-alive:** `.github/workflows/keepalive.yml` pings `/health` every 10 minutes. Set the repo variable `PUBLIC_HOST` to your Render hostname. One always-on free service fits inside Render's 750 free hours a month.
- **Case files that survive restarts:** set `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` (free Upstash Redis, no card). Without them, cases live in `cases.json` and reset on redeploy.
- Belt and braces: give the Twilio number a Primary handler fail fallback (a TwiML Bin with `<Say>The detective's on another line. Call back in one minute.</Say>`).

## License
MIT
