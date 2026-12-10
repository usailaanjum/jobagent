"""
job_analyzer.py: break down a job posting and compare it to your experience.

How to run it (in a terminal, from the project folder):
    uv run job_analyzer.py jobs/<posting>.txt

What happens when you run it:
  1. Claude reads the posting and pulls out the requirements and keywords.
  2. Claude compares those with your profile and suggests how to position your experience.
  3. The results are saved as a readable report, reports/<posting>.md, plus a .json copy
     of the raw data that future tools (resume tailoring, interview prep) can reuse.

How this file is organized, top to bottom:
  - Step 1:      the shape of the requirements, Claude's instructions, and the function that asks
  - Step 2:      the same three things for the fit analysis
  - The report:  turns the analysis into Markdown text
  - Running it:  loads your files, runs both steps in order, and saves the report
"""

# ---------------------------------------------------------------------------
# Imports: code from Python itself, installed packages, and our own files
# ---------------------------------------------------------------------------

import json                 # converts Python data to JSON text (for the .json copy)
import sys                  # reads what you typed in the terminal, and exits with a message
from datetime import date   # today's date, for the bottom of the report
from pathlib import Path    # works with file and folder paths
from typing import Literal  # a type hint meaning "only one of these exact values"

from pydantic import BaseModel, Field  # describes the shape of data (see Step 1 below)

# Our own helpers, from claude_api.py in this same folder.
from claude_api import MODEL, ClaudeError, ask_claude


# ---------------------------------------------------------------------------
# Where things live
# ---------------------------------------------------------------------------
# __file__ is the path of this file, so .parent is the project folder. Building paths
# from it means the script finds its folders no matter where you run it from.
# The "/" joins path pieces: PROJECT_DIR / "profile" means ".../jobagent/profile".
PROJECT_DIR = Path(__file__).parent
PROFILE_DIR = PROJECT_DIR / "profile"  # your experience
REPORTS_DIR = PROJECT_DIR / "reports"  # where reports get saved

# The blank template in profile/experience.md starts with this text. If it's still
# there, the profile hasn't been filled in yet (load_profile checks for it).
TEMPLATE_MARKER = "<!-- TEMPLATE"


# ---------------------------------------------------------------------------
# Step 1: what the employer is asking for
# ---------------------------------------------------------------------------
# A class that inherits from BaseModel is a Pydantic "model": a description of the
# data we want. Each line is one field: a name, a type (str = text, list[str] = a list
# of texts) and, optionally, a description.
#
# This class does two jobs:
#   - It's sent to Claude as the required format of its answer, and the descriptions
#     act as extra instructions. Change a description and you change what Claude
#     writes in that field.
#   - When the answer comes back, Pydantic checks it and turns it into a Python
#     object, so the code can use job.job_title, job.must_have and so on.

class JobRequirements(BaseModel):
    job_title: str
    company: str = Field(description="Company name, or 'Unknown' if the posting doesn't say")
    seniority: str = Field(description="e.g. Intern, Entry-level, Mid-level, Senior")
    role_summary: str = Field(description="Two plain-English sentences: what this person will actually do, and why the team is hiring")
    must_have: list[str] = Field(description="Hard requirements, one per item")
    nice_to_have: list[str] = Field(description="Preferred or bonus qualifications, one per item")
    responsibilities: list[str] = Field(description="Main day-to-day duties as short phrases")
    # ATS stands for applicant tracking system: software many companies use to filter
    # resumes by keyword before a person ever reads them.
    ats_keywords: list[str] = Field(description="Every term a recruiter or applicant tracking system would scan for (tools, technologies, methods, certifications, domain terms), in the posting's exact wording")
    hidden_signals: list[str] = Field(description="What the posting implies without saying outright")


# The system prompt for Step 1: the rules Claude follows when breaking down a posting.
# Edit this wording to change how Claude reads postings.
# Triple quotes let a string span several lines. The backslash right after the opening
# quotes stops the text from starting with an empty line.
EXTRACT_INSTRUCTIONS = """\
You break down job postings for a job seeker, so the employer's requirements can be compared against the candidate's experience.

- Separate hard requirements from preferences. "Required", "must have" and "X+ years" usually signal a must-have; "preferred", "bonus", "nice to have" and "familiarity with" usually signal a nice-to-have. When the posting doesn't say, judge by emphasis and placement.
- Split compound requirements into separate items: "Python and SQL" becomes two.
- Keep keywords in the posting's exact wording ("stakeholder management", not "managing stakeholders"). Applicant tracking systems and recruiters match on literal terms.
- Hidden signals must be grounded in the text: repeated themes, cues about team size or pace, problems the team seems to be hiring someone to solve."""


def extract_requirements(posting: str) -> JobRequirements:
    """Step 1: ask Claude to pull the requirements and keywords out of a job posting."""
    # The message we send: the posting wrapped in tags, then the request.
    # The <job_posting> tags show Claude exactly where the posting starts and ends.
    # "\n" is a line break. The f before the quotes lets {posting} be filled in.
    prompt = f"<job_posting>\n{posting}\n</job_posting>\n\nBreak down this job posting."
    # Send it, and get back a JobRequirements object.
    return ask_claude(EXTRACT_INSTRUCTIONS, prompt, JobRequirements)


# ---------------------------------------------------------------------------
# Step 2: how your experience fits, and how to position it
# ---------------------------------------------------------------------------
# FitAnalysis (further down) is the full answer for Step 2. It's built from the smaller
# classes right below, which come first because Python needs a class defined before
# another class can use it.

# One row of the "how your experience matches" table.
class RequirementMatch(BaseModel):
    requirement: str
    # Literal[...] means the value must be exactly one of these options.
    priority: Literal["must-have", "nice-to-have"]
    rating: Literal["strong", "partial", "gap"] = Field(description="strong: clear, direct evidence. partial: related or transferable experience. gap: nothing in the profile")
    evidence: str = Field(description="The specific role, project or skill in the profile that supports this, or an empty string for a gap")


# A keyword you've earned through real experience but don't mention yet.
class KeywordToAdd(BaseModel):
    keyword: str
    where: str = Field(description="Which part of the profile earns this keyword, and where to work it in")


# One resume bullet, before and after being rewritten for this job.
class BulletRewrite(BaseModel):
    original: str = Field(description="The existing bullet or experience from the profile")
    rewritten: str = Field(description="The same experience in the job's vocabulary, with placeholders like [X%] for numbers the profile doesn't give")
    targets: str = Field(description="The requirements or keywords the rewrite now hits")


# Something the job asks for that your profile doesn't show, plus how to handle it.
class Gap(BaseModel):
    gap: str
    how_to_address: str = Field(description="Honest ways to handle it: adjacent experience to highlight, how to frame it in a cover letter or interview, or a quick way to build the skill")


# The full answer for Step 2. Fields like list[RequirementMatch] hold lists of the
# smaller objects defined above.
class FitAnalysis(BaseModel):
    overall_fit: Literal["Strong fit", "Good fit", "Partial fit", "Stretch"]
    fit_summary: str = Field(description="Two or three candid sentences: why this rating, the biggest strengths and the biggest risks")
    requirement_matches: list[RequirementMatch] = Field(description="One entry for every must-have and nice-to-have")
    keywords_you_already_use: list[str]
    keywords_to_add: list[KeywordToAdd] = Field(description="Keywords the candidate has earned through real experience but doesn't mention")
    keywords_unsupported: list[str] = Field(description="Keywords with no supporting evidence in the profile")
    selling_points: list[str] = Field(description="The 3-5 strongest angles to lead with for this role, most compelling first")
    tailored_summary: str = Field(description="A 2-3 sentence professional summary for the top of the resume, aimed at this role, using only facts from the profile")
    bullet_rewrites: list[BulletRewrite] = Field(description="The 3-6 most relevant bullets, rewritten for this job")
    gaps: list[Gap] = Field(description="The most important gaps, must-haves first, and how to handle each")


# The system prompt for Step 2: the rules Claude follows as your career coach.
# The first rule is the most important one: Claude must never make up experience.
FIT_INSTRUCTIONS = """\
You are a career coach helping a job seeker position their real experience for a specific role. You'll receive the job posting, the requirements extracted from it, and the candidate's experience profile.

- Work only from the profile. Never invent experience, skills, tools, employers, titles or numbers. Your job is reframing: emphasize what's relevant, describe what the candidate actually did in the employer's vocabulary, and draw honest connections from transferable experience.
- If a bullet would be stronger with a number the profile doesn't give, write a placeholder such as [X%] or [N users] so the candidate can fill it in only if they know the real figure.
- Be candid about fit. The candidate uses this to decide where to spend their application time, so a clear-eyed "Stretch" with a plan is more useful than false encouragement.
- Assess every must-have and nice-to-have requirement.
- Sort the job's keywords into three groups: ones the candidate already uses; ones they've earned through real experience but don't mention (say where each belongs); and ones with no supporting evidence, which they should not claim."""


def analyze_fit(posting: str, job: JobRequirements, profile: str) -> FitAnalysis:
    """Step 2: ask Claude to compare the job's requirements with your profile."""
    # The message has three labeled parts: the original posting, the Step 1 result, and
    # your profile. job.model_dump_json() turns the Step 1 object back into JSON text so
    # it can go in the message. Strings placed side by side inside parentheses are
    # joined into one long string.
    prompt = (
        f"<job_posting>\n{posting}\n</job_posting>\n\n"
        f"<extracted_requirements>\n{job.model_dump_json(indent=2)}\n</extracted_requirements>\n\n"
        f"<candidate_profile>\n{profile}\n</candidate_profile>\n\n"
        "Analyze how well this candidate fits the role and how they should position their experience for it."
    )
    # Send it, and get back a FitAnalysis object.
    return ask_claude(FIT_INSTRUCTIONS, prompt, FitAnalysis)


# ---------------------------------------------------------------------------
# The report: turn the analysis into Markdown
# ---------------------------------------------------------------------------
# Markdown is plain text with simple formatting marks: "#" starts a heading, "**bold**"
# makes bold text, "- " starts a bullet point, ">" makes a quote, and "|" builds tables.
# VS Code's preview (and GitHub) show it nicely formatted.

# A dictionary: it looks up each rating and gives back its icon.
# For example, RATING_ICONS["gap"] is "❌".
RATING_ICONS = {"strong": "✅", "partial": "🟡", "gap": "❌"}


def bullets(items: list[str]) -> list[str]:
    """Turn a list of texts into Markdown bullet lines, or a single "- none" if it's empty."""
    # [f"- {item}" for item in items] is a "list comprehension": it builds a new list by
    # putting "- " in front of every item. An empty list counts as false, so when there
    # are no items, "or" falls back to ["- none"].
    return [f"- {item}" for item in items] or ["- none"]


def table_cell(text: str) -> str:
    """Make text safe to put inside one cell of a Markdown table."""
    # A "|" would start a new column, so add a backslash to show it as a normal
    # character. A line break would end the table row, so swap it for a space.
    # An empty cell shows a dash instead.
    return text.replace("|", "\\|").replace("\n", " ") or "—"


def render_report(job: JobRequirements, fit: FitAnalysis) -> str:
    """Build the full Markdown report from the Step 1 and Step 2 results."""
    # The report is built as a list of lines, then joined into one text at the end.
    # A "*" in front of a function call (like *bullets(...)) spreads the lines it returns
    # into this list, rather than putting a list inside the list.

    # --- Title, overall fit, and what the role is about ---
    lines = [
        f"# {job.job_title}, {job.company}",
        f"**Seniority:** {job.seniority} · **Overall fit:** {fit.overall_fit}",
        "",
        f"> {fit.fit_summary}",
        "",
        "## What the role is really about",
        job.role_summary,
        "",
        "**Reading between the lines:**",
        *bullets(job.hidden_signals),
        "",
        # The start of the matches table: a header row, then a row of dashes that
        # tells Markdown "this is a table".
        "## How your experience matches",
        "| | Requirement | Priority | Your evidence |",
        "|---|---|---|---|",
    ]

    # --- One table row per requirement, must-haves first ---
    # sorted() needs a "key" to sort by. lambda m: ... is a tiny unnamed function; here
    # it gives False for must-haves and True for nice-to-haves. False sorts before True,
    # so must-haves come first, and each group keeps its original order.
    must_haves_first = sorted(fit.requirement_matches, key=lambda m: m.priority != "must-have")
    for m in must_haves_first:
        lines.append(f"| {RATING_ICONS[m.rating]} | {table_cell(m.requirement)} | {m.priority} | {table_cell(m.evidence)} |")

    # --- Keywords, selling points and resume summary ---
    # "lines += [...]" adds more lines to the end of the list.
    # ", ".join(some_list) joins the items into one text with commas between them.
    # enumerate(..., 1) numbers the items starting from 1 (1, 2, 3...).
    lines += [
        "",
        "✅ strong · 🟡 partial or transferable · ❌ gap",
        "",
        "## Keywords",
        f"**Already in your profile:** {', '.join(fit.keywords_you_already_use) or 'none'}",
        "",
        "**Add these (you have the experience):**",
        *bullets([f"**{k.keyword}**: {k.where}" for k in fit.keywords_to_add]),
        "",
        f"**Don't claim these (no evidence in your profile):** {', '.join(fit.keywords_unsupported) or 'none'}",
        "",
        "## How to position yourself",
        "### Lead with",
        *[f"{i}. {point}" for i, point in enumerate(fit.selling_points, 1)],
        "",
        "### Tailored resume summary",
        f"> {fit.tailored_summary}",
        "",
        "### Rewritten bullets",
    ]

    # --- Each rewritten bullet: what it targets, then before and after ---
    for b in fit.bullet_rewrites:
        lines += [f"*Targets: {b.targets}*", f"- Before: {b.original}", f"- After: **{b.rewritten}**", ""]

    # --- Gaps, then a footer line ---
    lines += [
        "## Gaps and how to handle them",
        *bullets([f"**{g.gap}**: {g.how_to_address}" for g in fit.gaps]),
        "",
        "---",
        f"*Generated {date.today()} with {MODEL}. Check that every rewrite is accurate before you use it.*",
    ]

    # Join all the lines into one text, with a line break between each.
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Running it: load your files, run both steps, save the report
# ---------------------------------------------------------------------------

def load_profile() -> str:
    """Read every .md and .txt file in profile/ into one block of text."""
    # glob("*.md") finds every file ending in .md; sorted() puts them in name order.
    files = sorted(PROFILE_DIR.glob("*.md")) + sorted(PROFILE_DIR.glob("*.txt"))
    # Read each file and join them all together, with a blank line between files.
    profile = "\n\n".join(f.read_text() for f in files)

    # Stop with a helpful message if there's nothing to work with.
    # .strip() removes spaces and blank lines, so a file with only whitespace counts
    # as empty. sys.exit("...") prints the message and ends the program.
    if not profile.strip():
        sys.exit("No experience found. Add yours to profile/experience.md first.")
    if TEMPLATE_MARKER in profile:
        sys.exit(
            "profile/experience.md is still the template. Fill it in with your experience, "
            "and delete the TEMPLATE line at the top, before analyzing jobs."
        )
    return profile


def main() -> None:
    """Run the whole analysis: read the files, ask Claude twice, save the report."""

    # --- 1. Check the command was typed correctly ---
    # sys.argv is the list of words typed after "uv run". For
    # "uv run job_analyzer.py jobs/sample-posting.txt" it's
    # ["job_analyzer.py", "jobs/sample-posting.txt"], so it should have exactly 2 items.
    if len(sys.argv) != 2:
        sys.exit("Usage: uv run job_analyzer.py jobs/<posting>.txt")
    posting_path = Path(sys.argv[1])
    if not posting_path.is_file():
        sys.exit(f"Couldn't find {posting_path}. Paste the job posting into a text file in jobs/ first.")

    # --- 2. Read the job posting and your profile ---
    posting = posting_path.read_text()
    profile = load_profile()

    # --- 3. Ask Claude: first extract the requirements, then compare them with you ---
    # If either call raises a ClaudeError, show its message and stop.
    try:
        print("Step 1/2: Pulling the requirements and keywords out of the posting...")
        job = extract_requirements(posting)
        print(f"Step 2/2: Comparing {job.job_title} at {job.company} against your profile...")
        fit = analyze_fit(posting, job, profile)
    except ClaudeError as e:
        sys.exit(f"Error: {e}")

    # --- 4. Save the report ---
    # Create the reports folder if it doesn't exist yet (exist_ok=True: no error if it does).
    REPORTS_DIR.mkdir(exist_ok=True)
    # .stem is the file name without its folder or extension: "jobs/sample-posting.txt"
    # becomes "sample-posting", so the report is saved as reports/sample-posting.md.
    report_path = REPORTS_DIR / f"{posting_path.stem}.md"
    report_path.write_text(render_report(job, fit))
    # Also save the raw data as JSON (same name, .json instead of .md) for future tools.
    # model_dump() turns each Pydantic object into a plain dictionary, and json.dumps()
    # turns the dictionaries into JSON text, indented 2 spaces so it's easy to read.
    report_path.with_suffix(".json").write_text(
        json.dumps({"job": job.model_dump(), "fit": fit.model_dump()}, indent=2)
    )

    # --- 5. Tell you the result and where the report is ---
    print(f"\n{fit.overall_fit}. Full report: {report_path}")


# This is true only when you run this file directly (uv run job_analyzer.py), not when
# another file imports it. That way a future script can reuse pieces like load_profile()
# without kicking off a whole analysis.
if __name__ == "__main__":
    main()
