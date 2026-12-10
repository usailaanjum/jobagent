# Job Search Agent

A personal job-hunting assistant built with Claude. Right now it does one thing:
**it breaks down a job posting and shows you how to position your experience for it.**

For each posting you get a report with:
- the must-have and nice-to-have requirements, and how your experience matches each one (✅ 🟡 ❌)
- keywords sorted three ways: ones you already use, ones you've earned but don't mention, and ones you shouldn't claim
- your strongest selling points, a tailored resume summary, and rewritten resume bullets
- your gaps, and honest ways to handle each

## One-time setup

1. **Get an API key.** Sign in at [console.anthropic.com](https://console.anthropic.com), add a few dollars of credit
   under Billing, then create a key under API Keys. API usage is billed separately from a Claude.ai subscription.
2. **Save the key.** Copy `.env.example` to a new file named `.env` and paste your key after `ANTHROPIC_API_KEY=`.
3. **Describe your experience.** Fill in `profile/experience.md`: paste in your resume, then add everything that
   didn't fit on it. Claude only uses what's in this file, so more detail means better advice.

You don't need to install Python yourself: `uv` sets it up the first time you run the script.

## Analyze a job

1. Copy the full job posting into a text file in `jobs/`, for example `jobs/acme-data-analyst.txt`.
2. Run:
   ```
   uv run job_analyzer.py jobs/acme-data-analyst.txt
   ```
3. Open `reports/acme-data-analyst.md` (in VS Code, right-click the file and choose "Open Preview").

`jobs/sample-posting.txt` is a fictional posting you can try first. Each run makes two Claude calls and prints
what each one cost.

## How it works

```
job posting ──► Claude call 1: extract requirements ──► requirements (JSON)
                                                              │
your profile ─────────────────────────────────────────────────┤
                                                              ▼
                                         Claude call 2: compare and position ──► report
```

Each call asks for **structured output**: Claude has to answer in JSON that matches a Pydantic model
(a Python class describing the fields), so the code always knows what it's getting back.

| File | What it does |
|---|---|
| `job_analyzer.py` | The analyzer: the instructions Claude gets, the shape of its answers, and the report. Start here. |
| `claude_api.py` | The one function that talks to Claude. The model and effort settings live here. |
| `profile/` | Your experience. Every `.md` and `.txt` file in it is used. |
| `jobs/` | Job postings to analyze. |
| `reports/` | Generated reports: `.md` to read, `.json` for future tools to reuse. |

## What's next

- **Resume tailoring:** turn a report into a tailored version of your resume.
- **Interview prep:** likely questions for the role, with STAR stories drawn from your profile.
- **Application tracker:** jobs, status and follow-up dates in one place.
- **Job discovery:** have Claude search the web for postings that match your profile.

Each of these can be another script like `job_analyzer.py` that reuses `claude_api.py`, your profile and the saved
`.json` reports. You don't need a multi-agent system for this. If you later want one chat-style assistant that decides
which step to run, these scripts become its tools.
