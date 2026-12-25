# Loom demo: voice agent + insurer console

## Before recording (once)

Open two PowerShell windows in the project folder.

```powershell
# 1. clean slate (old calls and test claims are moved to logs\archive, nothing is deleted)
& "C:\Users\tharshananth N\.conda\envs\voice_agent\python.exe" tools\demo_reset.py

# 2. window A: the voice agent (joins every call started from the web page)
& "C:\Users\tharshananth N\.conda\envs\voice_agent\python.exe" agent.py dev

# 3. window B: the web app
& "C:\Users\tharshananth N\.conda\envs\voice_agent\python.exe" a
```

In Chrome, open two windows side by side:
- left (narrow): http://localhost:8000/call (the caller)
- right (wide): http://localhost:8000/console (the insurer)

Wear earphones. Allow the microphone when Chrome asks.

## Scenes (about 5 minutes)

**1. File a claim by voice (2 min)**
- Click **Start call**. The console shows a new live call.
- Say: "I want to file a claim for my mother."
- Policy: "H P one zero zero two three four five six". Date of birth: "fourteenth August nineteen seventy two".
- "My mother." Then all at once: "Hip pain, admitted fifth December twenty twenty six, Sunrise Multi Speciality Hospital, Lucknow, bill ninety thousand."
- After the read-back, say "Yes, correct". The agent reads out the claim ID.
- Point at the console: each step appears as it happens (verified, details saved, read-back, confirmed, claim filed). The new claim appears in the Claims tab with **Filed by voice agent**.
- Say "No, that's all, thank you" to end the call.

**2. Status + document upload (2 min)**
- Start a new call. Say: "What is my claim status?"
- Policy: "H P one zero zero two three four five seven". Date of birth: "fifth March nineteen eighty five".
- The agent says documents are pending (discharge summary, pharmacy bills).
- Say: "How can I send the documents?" An upload link appears on the caller page, and the console shows **Upload link shared**.
- Open the link (on a phone on the same Wi-Fi, or in a new tab). Choose **Discharge summary** and upload any photo or PDF.
- The Documents tab in the console updates, and the claim card shows the document.

**3. The insurer acts, the agent knows (1 min)**
- In the console, open CLM-2026-0027 and change the status to **Under review** with the note "Documents received, being assessed." Click **Save**.
- Start a call and ask for the status again (Lakshmi). The agent now says it is under review and that the documents were received.

**4. Callback ticket review (30 s)**
- In a call, say "I want to talk to a person", then "Yes".
- In the Tickets tab, the new callback ticket appears. Open it, click **Open transcript**, write a review note, click **Mark done**.

## Points to say on the recording
- The LLM speaks naturally, but code owns the facts and actions: identity checks, the amounts, filing (never twice), tickets.
- The agent never says "approved". Every sentence passes guardrails before it is spoken.
- English, Hindi and Tamil.
- All data is fictional.

## If something goes wrong
- Caller page says "Could not connect": check that window A (agent) is running and `.env` is in the folder.
- The phone can't open the link: Windows Firewall may block port 8000. Open the link in a laptop tab instead.
- The console shows old calls: run step 1 again (with both windows stopped).
