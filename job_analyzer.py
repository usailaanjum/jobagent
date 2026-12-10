"""Job analyzer: break down a job posting and compare it to your experience.

Usage:
    uv run job_analyzer.py jobs/<posting>.txt

It makes two Claude calls, one after the other:
  1. Extract the requirements and keywords from the posting.
  2. Compare them to your profile and suggest how to position your experience.
The report is saved to reports/<posting>.md, with a .json copy that future tools
(resume tailoring, interview prep) can reuse.
"""

import json
import sys
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from claude_api import MODEL, ClaudeError, ask_claude

PROJECT_DIR = Path(__file__).parent
PROFILE_DIR = PROJECT_DIR / "profile"
REPORTS_DIR = PROJECT_DIR / "reports"
TEMPLATE_MARKER = "<!-- TEMPLATE"


# ---------------------------------------------------------------------------
# Step 1: what the employer is asking for
# ---------------------------------------------------------------------------

class JobRequirements(BaseModel):
    job_title: str
    company: str = Field(description="Company name, or 'Unknown' if the posting doesn't say")
    seniority: str = Field(description="e.g. Intern, Entry-level, Mid-level, Senior")
    role_summary: str = Field(description="Two plain-English sentences: what this person will actually do, and why the team is hiring")
    must_have: list[str] = Field(description="Hard requirements, one per item")
    nice_to_have: list[str] = Field(description="Preferred or bonus qualifications, one per item")
    responsibilities: list[str] = Field(description="Main day-to-day duties as short phrases")
    ats_keywords: list[str] = Field(description="Every term a recruiter or applicant tracking system would scan for (tools, technologies, methods, certifications, domain terms), in the posting's exact wording")
    hidden_signals: list[str] = Field(description="What the posting implies without saying outright")


EXTRACT_INSTRUCTIONS = """\
You break down job postings for a job seeker, so the employer's requirements can be compared against the candidate's experience.

- Separate hard requirements from preferences. "Required", "must have" and "X+ years" usually signal a must-have; "preferred", "bonus", "nice to have" and "familiarity with" usually signal a nice-to-have. When the posting doesn't say, judge by emphasis and placement.
- Split compound requirements into separate items: "Python and SQL" becomes two.
- Keep keywords in the posting's exact wording ("stakeholder management", not "managing stakeholders"). Applicant tracking systems and recruiters match on literal terms.
- Hidden signals must be grounded in the text: repeated themes, cues about team size or pace, problems the team seems to be hiring someone to solve."""


def extract_requirements(posting: str) -> JobRequirements:
    prompt = f"<job_posting>\n{posting}\n</job_posting>\n\nBreak down this job posting."
    return ask_claude(EXTRACT_INSTRUCTIONS, prompt, JobRequirements)


# ---------------------------------------------------------------------------
# Step 2: how your experience fits, and how to position it
# ---------------------------------------------------------------------------

class RequirementMatch(BaseModel):
    requirement: str
    priority: Literal["must-have", "nice-to-have"]
    rating: Literal["strong", "partial", "gap"] = Field(description="strong: clear, direct evidence. partial: related or transferable experience. gap: nothing in the profile")
    evidence: str = Field(description="The specific role, project or skill in the profile that supports this, or an empty string for a gap")


class KeywordToAdd(BaseModel):
    keyword: str
    where: str = Field(description="Which part of the profile earns this keyword, and where to work it in")


class BulletRewrite(BaseModel):
    original: str = Field(description="The existing bullet or experience from the profile")
    rewritten: str = Field(description="The same experience in the job's vocabulary, with placeholders like [X%] for numbers the profile doesn't give")
    targets: str = Field(description="The requirements or keywords the rewrite now hits")


class Gap(BaseModel):
    gap: str
    how_to_address: str = Field(description="Honest ways to handle it: adjacent experience to highlight, how to frame it in a cover letter or interview, or a quick way to build the skill")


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


FIT_INSTRUCTIONS = """\
You are a career coach helping a job seeker position their real experience for a specific role. You'll receive the job posting, the requirements extracted from it, and the candidate's experience profile.

- Work only from the profile. Never invent experience, skills, tools, employers, titles or numbers. Your job is reframing: emphasize what's relevant, describe what the candidate actually did in the employer's vocabulary, and draw honest connections from transferable experience.
- If a bullet would be stronger with a number the profile doesn't give, write a placeholder such as [X%] or [N users] so the candidate can fill it in only if they know the real figure.
- Be candid about fit. The candidate uses this to decide where to spend their application time, so a clear-eyed "Stretch" with a plan is more useful than false encouragement.
- Assess every must-have and nice-to-have requirement.
- Sort the job's keywords into three groups: ones the candidate already uses; ones they've earned through real experience but don't mention (say where each belongs); and ones with no supporting evidence, which they should not claim."""


def analyze_fit(posting: str, job: JobRequirements, profile: str) -> FitAnalysis:
    prompt = (
        f"<job_posting>\n{posting}\n</job_posting>\n\n"
        f"<extracted_requirements>\n{job.model_dump_json(indent=2)}\n</extracted_requirements>\n\n"
        f"<candidate_profile>\n{profile}\n</candidate_profile>\n\n"
        "Analyze how well this candidate fits the role and how they should position their experience for it."
    )
    return ask_claude(FIT_INSTRUCTIONS, prompt, FitAnalysis)


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

RATING_ICONS = {"strong": "✅", "partial": "🟡", "gap": "❌"}


def bullets(items: list[str]) -> list[str]:
    return [f"- {item}" for item in items] or ["- none"]


def table_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ") or "—"


def render_report(job: JobRequirements, fit: FitAnalysis) -> str:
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
        "## How your experience matches",
        "| | Requirement | Priority | Your evidence |",
        "|---|---|---|---|",
    ]
    must_haves_first = sorted(fit.requirement_matches, key=lambda m: m.priority != "must-have")
    for m in must_haves_first:
        lines.append(f"| {RATING_ICONS[m.rating]} | {table_cell(m.requirement)} | {m.priority} | {table_cell(m.evidence)} |")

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
    for b in fit.bullet_rewrites:
        lines += [f"*Targets: {b.targets}*", f"- Before: {b.original}", f"- After: **{b.rewritten}**", ""]

    lines += [
        "## Gaps and how to handle them",
        *bullets([f"**{g.gap}**: {g.how_to_address}" for g in fit.gaps]),
        "",
        "---",
        f"*Generated {date.today()} with {MODEL}. Check that every rewrite is accurate before you use it.*",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Running it
# ---------------------------------------------------------------------------

def load_profile() -> str:
    """Read every .md and .txt file in profile/ into one block of text."""
    files = sorted(PROFILE_DIR.glob("*.md")) + sorted(PROFILE_DIR.glob("*.txt"))
    profile = "\n\n".join(f.read_text() for f in files)
    if not profile.strip():
        sys.exit("No experience found. Add yours to profile/experience.md first.")
    if TEMPLATE_MARKER in profile:
        sys.exit(
            "profile/experience.md is still the template. Fill it in with your experience, "
            "and delete the TEMPLATE line at the top, before analyzing jobs."
        )
    return profile


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Usage: uv run job_analyzer.py jobs/<posting>.txt")
    posting_path = Path(sys.argv[1])
    if not posting_path.is_file():
        sys.exit(f"Couldn't find {posting_path}. Paste the job posting into a text file in jobs/ first.")
    posting = posting_path.read_text()
    profile = load_profile()

    try:
        print("Step 1/2: Pulling the requirements and keywords out of the posting...")
        job = extract_requirements(posting)
        print(f"Step 2/2: Comparing {job.job_title} at {job.company} against your profile...")
        fit = analyze_fit(posting, job, profile)
    except ClaudeError as e:
        sys.exit(f"Error: {e}")

    REPORTS_DIR.mkdir(exist_ok=True)
    report_path = REPORTS_DIR / f"{posting_path.stem}.md"
    report_path.write_text(render_report(job, fit))
    report_path.with_suffix(".json").write_text(
        json.dumps({"job": job.model_dump(), "fit": fit.model_dump()}, indent=2)
    )
    print(f"\n{fit.overall_fit}. Full report: {report_path}")


if __name__ == "__main__":
    main()
