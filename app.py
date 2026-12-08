"""Alibi Hotline server: Twilio ConversationRelay <-> Gemini detective.

Run:  uvicorn app:app --port 8080   (expose with ngrok, set PUBLIC_HOST)
Twilio number voice webhook: POST https://PUBLIC_HOST/voice
"""
import asyncio
import json
import os
from xml.sax.saxutils import escape

from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

load_dotenv()
from detective import CaseStore, Detective  # noqa: E402

app = FastAPI()
store = CaseStore()
det = Detective()
HOST = os.getenv("PUBLIC_HOST", "localhost:8080")
VOICE = os.getenv("TTS_VOICE", "en-US-Journey-D")  # gravelly male; try others in Twilio's voice list
CALLBACK_DELAY = int(os.getenv("CALLBACK_DELAY_SEC", "60"))


def twiml(body: str) -> Response:
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>', media_type="text/xml")


@app.api_route("/health", methods=["GET", "HEAD", "POST"])
async def health():
    """Keep-alive target: a ping every 10 min stops Render's free tier from sleeping."""
    return {"ok": True, "open_cases": len(store.cases)}


@app.post("/voice")
async def voice(request: Request):
    form = await request.form()
    caller = form.get("From", "unknown")
    case = store.get(caller)
    case.calls += 1
    store.save()
    greeting = escape(det.opening(case), {'"': "&quot;"})
    return twiml(
        f'<Connect><ConversationRelay url="wss://{HOST}/ws" welcomeGreeting="{greeting}" '
        f'ttsProvider="Google" voice="{VOICE}" interruptible="any" dtmfDetection="true">'
        f'<Parameter name="caller" value="{escape(caller)}"/></ConversationRelay></Connect>'
    )


@app.websocket("/ws")
async def ws(socket: WebSocket):
    await socket.accept()
    caller, case = None, None
    last_spoken = ""  # what the detective was saying, for interrupt handling
    interrupted = None
    task = None

    async def speak(said: str, cut: str | None):
        nonlocal last_spoken
        last_spoken = ""
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()

        def run():
            for tok in det.reply_stream(case, said, cut):
                loop.call_soon_threadsafe(q.put_nowait, tok)
            loop.call_soon_threadsafe(q.put_nowait, None)

        fut = loop.run_in_executor(None, run)
        while (tok := await q.get()) is not None:
            last_spoken += tok
            await socket.send_text(json.dumps({"type": "text", "token": tok, "last": False}))
        await socket.send_text(json.dumps({"type": "text", "token": "", "last": True}))
        await fut
        await loop.run_in_executor(None, det.update_notes, case, said)
        store.save()

    try:
        while True:
            msg = json.loads(await socket.receive_text())
            t = msg.get("type")
            if t == "setup":
                caller = msg.get("customParameters", {}).get("caller") or msg.get("from", "unknown")
                case = store.get(caller)
            elif t == "prompt" and msg.get("last", True):
                if task and not task.done():
                    task.cancel()
                task = asyncio.create_task(speak(msg.get("voicePrompt", ""), interrupted))
                interrupted = None
            elif t == "interrupt":
                # caller barged in: stop generating, remember where he was cut off
                if task and not task.done():
                    task.cancel()
                interrupted = msg.get("utteranceUntilInterrupt") or last_spoken
            elif t == "error":
                print("relay error:", msg)
    except WebSocketDisconnect:
        pass
    finally:
        if task and not task.done():
            task.cancel()
        if case and caller and caller != "unknown" and case.claims:
            asyncio.create_task(callback(caller, case))


async def callback(caller: str, case):
    """A minute after hang-up, the detective calls back with the verdict."""
    await asyncio.sleep(CALLBACK_DELAY)
    text = await asyncio.get_running_loop().run_in_executor(None, det.verdict, case)
    store.save()
    if os.getenv("MOCK") == "1" or not os.getenv("TWILIO_ACCOUNT_SID"):
        print("VERDICT (no call placed):", text)
        return
    from twilio.rest import Client
    client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"])
    client.calls.create(
        to=caller, from_=os.environ["TWILIO_NUMBER"],
        twiml=f'<Response><Pause length="1"/><Say voice="Google.{VOICE}">{escape(text)}</Say></Response>',
    )
