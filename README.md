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

## License
MIT
