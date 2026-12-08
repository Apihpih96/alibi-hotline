"""Talk to the detective in the terminal (no Twilio, no call minutes).
Usage: python cli.py            (needs GEMINI_API_KEY, or MOCK=1)
Type /cut to simulate interrupting him, /bye to hang up and get the verdict.
"""
from dotenv import load_dotenv

load_dotenv()
from detective import Detective, new_case  # noqa: E402

det = Detective()
case = new_case()
case.calls = 1
print(f"[case {case.number}: {case.victim} at {case.scene}, {case.time}; hidden clue: {case.suspect_clue}]")
print("MULVANEY:", det.opening(case))
cut = None
while True:
    said = input("YOU: ").strip()
    if said == "/bye":
        print("\nMULVANEY (callback):", det.verdict(case))
        print("claims:", case.claims, "\ncontradictions:", case.contradictions)
        break
    if said.startswith("/cut"):
        cut = "Listen, pal, I've been doing this twenty years and"
        said = said[4:].strip() or "Wait, wait, hold on."
    print("MULVANEY: ", end="", flush=True)
    for tok in det.reply_stream(case, said, cut):
        print(tok, end="", flush=True)
    print()
    cut = None
    det.update_notes(case, said)
