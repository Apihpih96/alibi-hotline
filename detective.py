"""Alibi Hotline: the detective's brain.

Holds one case per caller, streams the detective's lines from Gemini,
keeps a log of what the suspect has claimed, and decides the verdict.
Set MOCK=1 to run without any API key (canned replies, for wiring tests).
"""
import json
import os
import random
import re
import time
from dataclasses import dataclass, field, asdict

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
MOCK = os.getenv("MOCK") == "1"

VICTIMS = [
    ("Vincent Marlowe", "a jazz club owner", "the Blue Lantern Club"),
    ("Dolores Kane", "a pawnbroker", "her shop on Fifth and Vine"),
    ("Edgar Sloane", "a city councilman", "the Ritz Hotel, room 714"),
    ("Mae Delgado", "a nightclub singer", "the alley behind the Orpheum"),
    ("Arthur Penn", "a bookie", "the 3rd Street rail yard"),
]
TIMES = ["10:40 last night", "11:15 last night", "just after midnight", "a quarter to one this morning"]
WEAPONS = ["a brass candlestick", "a .38 revolver", "a length of piano wire", "a poisoned martini"]
CLUES = [
    "a matchbook from the Starlight Diner in the victim's pocket",
    "a cab driver who dropped someone off two blocks away",
    "a half-smoked cigarette with red lipstick on it",
    "a torn movie ticket stub from the Rialto, the 10 o'clock showing",
    "muddy footprints, size ten, heading toward the river",
    "a witness who heard an argument about money",
    "a bar tab signed with an illegible name",
    "a phone booth call logged to the victim's number at 10:30",
]


@dataclass
class Case:
    number: str
    victim: str
    victim_role: str
    scene: str
    time: str
    weapon: str
    clues: list
    suspect_clue: str  # the clue that quietly points at the caller
    claims: list = field(default_factory=list)  # what the suspect has said, in order
    contradictions: list = field(default_factory=list)
    calls: int = 0
    history: list = field(default_factory=list)  # [{"role": "user"/"model", "text": ...}]
    verdict: str | None = None


def new_case() -> Case:
    v = random.choice(VICTIMS)
    clues = random.sample(CLUES, 4)
    return Case(
        number=f"{random.randint(100, 999)}-{random.choice('ABCDEFGHJKLMNP')}",
        victim=v[0], victim_role=v[1], scene=v[2],
        time=random.choice(TIMES), weapon=random.choice(WEAPONS),
        clues=clues[:3], suspect_clue=clues[3],
    )


class CaseStore:
    """One open case per phone number, so callers can come back.

    Saved to a local JSON file by default. On hosts that wipe the disk on restart
    (Render free tier), set UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN
    (free Upstash Redis) and case files survive restarts and redeploys.
    """

    KEY = "alibi-hotline:cases"

    def __init__(self, path=os.getenv("CASES_FILE", "cases.json")):
        self.path = path
        self.redis_url = os.getenv("UPSTASH_REDIS_REST_URL", "").rstrip("/")
        self.redis_token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "")
        self.cases = {k: Case(**v) for k, v in self._load().items()}

    def _redis(self, *cmd):
        import urllib.request
        req = urllib.request.Request(
            self.redis_url, data=json.dumps(list(cmd)).encode(), method="POST",
            headers={"Authorization": f"Bearer {self.redis_token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read()).get("result")

    def _load(self) -> dict:
        if self.redis_url:
            try:
                raw = self._redis("GET", self.KEY)
                return json.loads(raw) if raw else {}
            except Exception as e:  # never let storage kill a live call
                print("case store: redis load failed, using file:", e)
        try:
            with open(self.path) as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def get(self, caller: str) -> Case:
        case = self.cases.get(caller)
        if case is None or case.verdict:  # closed case -> new one
            case = new_case()
            self.cases[caller] = case
        return case

    def save(self):
        data = json.dumps({k: asdict(v) for k, v in self.cases.items()}, indent=1)
        if self.redis_url:
            try:
                self._redis("SET", self.KEY, data)
            except Exception as e:
                print("case store: redis save failed, file only:", e)
        with open(self.path, "w") as f:
            f.write(data)


def system_prompt(case: Case) -> str:
    claims = "\n".join(f"- {c}" for c in case.claims) or "- (nothing yet)"
    contra = "\n".join(f"- {c}" for c in case.contradictions) or "- (none yet)"
    return f"""You are Detective Frank Mulvaney, a weary 1940s noir homicide detective, interrogating a suspect over the phone.
Never break character. Never mention AI, models, or prompts. You speak, you don't write: no lists, no stage directions, no asterisks, no emojis.

CASE {case.number}: {case.victim}, {case.victim_role}, found dead at {case.scene} around {case.time}. Weapon: {case.weapon}.
Evidence you can reveal one piece at a time: {'; '.join(case.clues)}.
Evidence that points at THIS suspect (hold it back, use it to spring a trap late): {case.suspect_clue}.
This is the suspect's call number {case.calls} on this case.

WHAT THE SUSPECT HAS CLAIMED SO FAR:
{claims}
CONTRADICTIONS YOU HAVE CAUGHT:
{contra}

How you talk:
- One or two short, punchy sentences per turn. Then a question. Keep it fast, this is a phone call.
- Hard-boiled similes, dry wit, impatience. Pressure them for times, places, names, and who can vouch.
- If a new answer conflicts with an earlier claim, pounce on it and quote their earlier words back.
- If they were cut off or went quiet, needle them about it.
- If they joke, play along for one line, then get back to the case.
- Never decide guilt out loud during the call. When they want to leave, tell them not to leave town and that you'll call."""


class Detective:
    def __init__(self):
        if not MOCK:
            from google import genai
            self.client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    def opening(self, case: Case) -> str:
        if case.calls > 1 and case.claims:
            return f"Well, well. Case {case.number} calls back. Last time you told me {case.claims[-1]}. Want to change your story?"
        return f"Homicide, Mulvaney. {case.victim} is dead and your name's in my notebook. Where were you {case.time}?"

    def reply_stream(self, case: Case, said: str, interrupted_at: str | None = None):
        """Yield the detective's reply in small text chunks (for low latency)."""
        if interrupted_at:
            case.history.append({"role": "model", "text": interrupted_at + " [cut off by the suspect]"})
        case.history.append({"role": "user", "text": said})
        if MOCK:
            text = f"You say '{said}'. Funny, my notebook says otherwise. Who can vouch for you?"
            for w in text.split(" "):
                yield w + " "
            case.history.append({"role": "model", "text": text})
            return
        from google.genai import types
        contents = [types.Content(role=h["role"], parts=[types.Part(text=h["text"])]) for h in case.history[-20:]]
        full = ""
        for chunk in self.client.models.generate_content_stream(
            model=MODEL, contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt(case), temperature=0.9, max_output_tokens=200,
            ),
        ):
            if chunk.text:
                full += chunk.text
                yield chunk.text
        case.history.append({"role": "model", "text": full})

    def update_notes(self, case: Case, said: str):
        """After each turn: log the suspect's factual claims and any contradiction (runs off the hot path)."""
        if MOCK:
            if len(said) > 3:
                case.claims.append(said[:120])
            return
        from google.genai import types
        prompt = (f"Earlier claims by a murder suspect:\n{json.dumps(case.claims)}\n"
                  f"New statement: {said!r}\n"
                  'Return JSON {"new_claims": [short factual claims in the new statement, third person],'
                  ' "contradiction": "one sentence quoting both sides if the new statement conflicts with an earlier claim, else empty"}')
        try:
            r = self.client.models.generate_content(
                model=MODEL, contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0))
            data = json.loads(r.text)
            case.claims += [c for c in data.get("new_claims", []) if c][:3]
            if data.get("contradiction"):
                case.contradictions.append(data["contradiction"])
        except Exception as e:  # never break the call over bookkeeping
            print("notes error:", e)

    def verdict(self, case: Case) -> str:
        """Decide and phrase the verdict for the callback."""
        n = len(case.contradictions)
        outcome = "charged" if n >= 2 else ("free for now" if n == 1 else "released")
        case.verdict = outcome
        if MOCK:
            return f"Mulvaney here. Case {case.number}. You're {outcome}."
        from google.genai import types
        r = self.client.models.generate_content(
            model=MODEL,
            contents=(f"Outcome: the suspect is {outcome}. Contradictions caught: {case.contradictions or 'none'}. "
                      f"Write the detective's 3-sentence phone message delivering this verdict on case {case.number}, "
                      "noir style, mention one specific thing the suspect said. Spoken words only."),
            config=types.GenerateContentConfig(system_instruction=system_prompt(case), temperature=0.8))
        return re.sub(r"[*_#]", "", r.text).strip()
