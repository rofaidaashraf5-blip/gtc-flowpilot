"""Deterministic offline analyzer.

This is the default AI provider. It performs real extraction over the free-text
answers: a skill lexicon with regular-expression patterns, experience signals,
a weighted track-relevance score, and question drafting from the skills that
were actually mentioned. The same input always produces the same output, which
is what makes the pipeline testable without an API key.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from ..domain import TRACKS, track_label
from ..models import AnalysisResult
from .base import AnalysisOutcome, ApplicationPayload


@dataclass(frozen=True)
class Skill:
    key: str
    label: str
    category: str
    patterns: tuple[str, ...]


def _skill(key: str, label: str, category: str, *patterns: str) -> Skill:
    return Skill(key=key, label=label, category=category, patterns=patterns)


SKILLS: tuple[Skill, ...] = (
    _skill("python", "Python", "language", r"\bpython\b", r"\bpy\b", r"\bpandas\b", r"\bnumpy\b"),
    _skill("javascript", "JavaScript", "language", r"\bjavascript\b", r"\bjs\b", r"\btypescript\b", r"\bnode\.?js\b"),
    _skill("sql", "SQL", "data", r"\bsql\b", r"\bpostgres(?:ql)?\b", r"\bmysql\b", r"\bsqlite\b", r"\bqueries\b"),
    _skill("html_css", "HTML/CSS", "frontend", r"\bhtml\b", r"\bcss\b", r"\btailwind\b", r"\bresponsive design\b"),
    _skill("react", "React", "frontend", r"\breact(?:\.?js)?\b", r"\bnext\.?js\b", r"\bjsx\b"),
    _skill("api_integration", "API integration", "integration", r"\bapi(?:s)?\b", r"\brest\b", r"\bwebhook(?:s)?\b", r"\bendpoints?\b"),
    _skill("llm_prompting", "LLM prompting", "ai", r"\bllm(?:s)?\b", r"\bprompt(?:s|ing)?\b", r"\bgpt\b", r"\bopenai\b", r"\bclaude\b"),
    _skill("workflow_automation", "Workflow automation", "automation", r"\bn8n\b", r"\bzapier\b", r"\bmake\.com\b", r"\bautomat(?:e|ed|ion)\b", r"\bworkflow(?:s)?\b"),
    _skill("data_analysis", "Data analysis", "data", r"\bdata analysis\b", r"\banalytics\b", r"\bdataset(?:s)?\b", r"\bcleaning data\b", r"\bstatistics\b"),
    _skill("data_visualisation", "Data visualisation", "data", r"\bvisualis(?:e|ation)\b", r"\bvisualiz(?:e|ation)\b", r"\bcharts?\b", r"\bdashboard(?:s)?\b", r"\bpower ?bi\b", r"\btableau\b"),
    _skill("excel", "Spreadsheets", "data", r"\bexcel\b", r"\bgoogle sheets?\b", r"\bspreadsheet(?:s)?\b"),
    _skill("testing", "Automated testing", "quality", r"\bpytest\b", r"\bunit tests?\b", r"\btesting\b", r"\bjest\b", r"\bplaywright\b"),
    _skill("git", "Git", "tooling", r"\bgit(?:hub)?\b", r"\bversion control\b", r"\bpull request(?:s)?\b"),
    _skill("docker", "Docker", "infrastructure", r"\bdocker\b", r"\bcontainer(?:s|ised|ized)?\b"),
    _skill("cloud", "Cloud deployment", "infrastructure", r"\baws\b", r"\bazure\b", r"\bgcp\b", r"\bgoogle cloud\b", r"\bdeploy(?:ed|ment)?\b", r"\brender\.com\b", r"\bvercel\b"),
    _skill("linux", "Linux shell", "tooling", r"\blinux\b", r"\bbash\b", r"\bshell script(?:s)?\b", r"\bcommand line\b"),
    _skill("fastapi", "FastAPI", "backend", r"\bfastapi\b", r"\bflask\b", r"\bdjango\b"),
    _skill("streamlit", "Streamlit", "frontend", r"\bstreamlit\b"),
    _skill("ml_fundamentals", "Machine learning fundamentals", "ai", r"\bmachine learning\b", r"\bscikit-?learn\b", r"\bclassifier\b", r"\bregression\b", r"\bmodel training\b"),
    _skill("nlp", "Natural language processing", "ai", r"\bnlp\b", r"\btext classification\b", r"\btokenis(?:e|ed)\b", r"\bembeddings?\b"),
    _skill("java", "Java", "language", r"\bjava\b", r"\bspring boot\b"),
    _skill("cpp", "C/C++", "language", r"\bc\+\+\b", r"\bc programming\b"),
    _skill("php", "PHP", "language", r"\bphp\b", r"\blaravel\b"),
    _skill("ui_ux", "UI/UX design", "design", r"\bfigma\b", r"\bui/?ux\b", r"\bwireframe(?:s)?\b", r"\buser research\b"),
    _skill("documentation", "Technical documentation", "communication", r"\bdocumentation\b", r"\btechnical writing\b", r"\bREADME\b"),
    _skill("project_management", "Project coordination", "communication", r"\bscrum\b", r"\bagile\b", r"\bjira\b", r"\bproject management\b", r"\bteam lead\b"),
    _skill("teaching", "Peer teaching", "communication", r"\bmentor(?:ing|ed)?\b", r"\btaught\b", r"\btutor(?:ing)?\b", r"\bworkshops?\b"),
)

SKILL_BY_KEY: dict[str, Skill] = {skill.key: skill for skill in SKILLS}

PROJECT_VERBS = (
    "built",
    "build",
    "developed",
    "develop",
    "designed",
    "shipped",
    "created",
    "implemented",
    "automated",
    "deployed",
    "wrote",
    "launched",
    "led",
    "maintained",
)

INTERNSHIP_PATTERNS = (
    r"\binternship\b",
    r"\bintern\b",
    r"\bplacement\b",
    r"\bpart[- ]time job\b",
    r"\bfreelanc(?:e|ed|ing)\b",
    r"\bworked (?:at|with|for)\b",
)

QUANTIFIED_RE = re.compile(
    r"\b\d+\s*(?:%|percent|users?|students?|records?|rows?|hours?|minutes?|applications?|clients?|projects?)\b",
    re.IGNORECASE,
)
YEARS_RE = re.compile(r"\b(\d+)\s*\+?\s*(?:years?|yrs?)\b", re.IGNORECASE)
MONTHS_RE = re.compile(r"\b(\d+)\s*\+?\s*months?\b", re.IGNORECASE)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")

RECOMMENDATION_TEXT = {
    "advance_to_review": "advance to human review",
    "hold_for_clarification": "hold for clarification before review",
    "needs_more_evidence": "needs more evidence before review",
}


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower())


def _match_skills(text: str) -> list[Skill]:
    found: list[Skill] = []
    for skill in SKILLS:
        if any(re.search(pattern, text, re.IGNORECASE) for pattern in skill.patterns):
            found.append(skill)
    return found


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in SENTENCE_SPLIT_RE.split(text or "") if part.strip()]


def _experience_items(payload: ApplicationPayload, projects: list[str]) -> list[str]:
    items: list[str] = []
    combined = _normalise(f"{payload.technical_background} {payload.project_experience}")
    years = [int(value) for value in YEARS_RE.findall(combined)]
    months = [int(value) for value in MONTHS_RE.findall(combined)]
    if years:
        items.append(f"States {max(years)} year(s) of hands-on practice in the technical background.")
    elif months:
        items.append(f"States {max(months)} month(s) of hands-on practice in the technical background.")
    for pattern in INTERNSHIP_PATTERNS:
        if re.search(pattern, combined):
            items.append("Describes supervised work experience (placement, internship or paid work).")
            break
    items.extend(projects)
    if not items:
        items.append("No concrete experience described beyond the stated motivation.")
    return items[:5]


def _projects(payload: ApplicationPayload) -> list[str]:
    picked: list[str] = []
    for sentence in _sentences(payload.project_experience):
        lowered = sentence.lower()
        if any(verb in lowered for verb in PROJECT_VERBS) and len(sentence.split()) >= 4:
            trimmed = sentence if len(sentence) <= 200 else sentence[:197].rstrip() + "..."
            picked.append(trimmed)
        if len(picked) == 3:
            break
    return picked


def _track_relevance(payload: ApplicationPayload, matched: Iterable[Skill]) -> float:
    track = TRACKS[payload.track]
    matched_keys = {skill.key for skill in matched}
    covered = [key for key in track.core_skills if key in matched_keys]
    skill_ratio = len(covered) / len(track.core_skills)
    combined = _normalise(
        f"{payload.technical_background} {payload.project_experience} {payload.motivation}"
    )
    keyword_hits = sum(1 for keyword in track.keywords if keyword in combined)
    keyword_ratio = min(1.0, keyword_hits / 4)
    experience_signal = 0.0
    project_verbs = sum(1 for verb in PROJECT_VERBS if verb in combined)
    if project_verbs >= 2:
        experience_signal += 0.4
    if any(re.search(pattern, combined) for pattern in INTERNSHIP_PATTERNS):
        experience_signal += 0.3
    if QUANTIFIED_RE.search(combined):
        experience_signal += 0.3
    score = 0.6 * skill_ratio + 0.25 * keyword_ratio + 0.15 * min(1.0, experience_signal)
    return round(max(0.0, min(1.0, score)), 2)


def _strengths(
    payload: ApplicationPayload,
    matched: list[Skill],
    covered: list[str],
    quantified: bool,
) -> list[str]:
    track = TRACKS[payload.track]
    strengths: list[str] = []
    if covered:
        labels = ", ".join(SKILL_BY_KEY[key].label for key in covered[:4])
        strengths.append(
            f"Evidence for {len(covered)} of {len(track.core_skills)} core skills for "
            f"{track.label}: {labels}."
        )
    extra = [skill.label for skill in matched if skill.key not in track.core_skills][:3]
    if extra:
        strengths.append(f"Adjacent strengths outside the core list: {', '.join(extra)}.")
    if any(re.search(pattern, _normalise(payload.technical_background + " " + payload.project_experience))
           for pattern in INTERNSHIP_PATTERNS):
        strengths.append("Describes supervised work experience, which shortens onboarding.")
    if quantified:
        strengths.append("Uses quantified outcomes, so impact claims can be verified in interview.")
    if payload.weekly_hours >= 12:
        strengths.append(
            f"Available {payload.weekly_hours} hours per week, which fits the {track.label} workload."
        )
    if payload.portfolio_url or payload.linkedin_url:
        strengths.append("Shared a link to previous work, so samples can be reviewed before interview.")
    if not strengths:
        strengths.append("Wrote a complete application covering background, projects and motivation.")
    return strengths


def _gaps(payload: ApplicationPayload, covered: list[str], quantified: bool) -> list[str]:
    track = TRACKS[payload.track]
    gaps: list[str] = []
    missing = [key for key in track.core_skills if key not in covered]
    for key in missing[:3]:
        gaps.append(f"No evidence of {SKILL_BY_KEY[key].label} in the submitted text.")
    if not payload.portfolio_url and "git" not in covered:
        gaps.append("No portfolio or repository link, so code samples cannot be reviewed yet.")
    if payload.weekly_hours < 10:
        gaps.append(
            f"Availability of {payload.weekly_hours} hours per week is below the 10 hour guideline."
        )
    if len(payload.project_experience.split()) < 30:
        gaps.append("Project descriptions are short; scope and personal ownership need clarifying.")
    if not quantified:
        gaps.append("No quantified outcomes (users, time saved, dataset size) were given.")
    return gaps[:4]


def _questions(
    payload: ApplicationPayload,
    matched: list[Skill],
    covered: list[str],
    missing: list[str],
) -> list[str]:
    track = TRACKS[payload.track]
    questions: list[str] = []
    for key in covered[:3]:
        label = SKILL_BY_KEY[key].label
        questions.append(
            f"You mentioned {label}. Walk me through a project where you used it and what you owned end to end."
        )
    if not covered and matched:
        label = matched[0].label
        questions.append(
            f"Your application mentions {label} outside the {track.label} core list. How would you apply it here?"
        )
    questions.append(track.scenario_question)
    if missing:
        label = SKILL_BY_KEY[missing[0]].label
        questions.append(
            f"The application shows no {label}. How would you close that gap in the first month?"
        )
    questions.append(
        f"You have {payload.weekly_hours} hours per week. How would you split them between coursework and the internship?"
    )
    return questions[:5]


def _recommendation(relevance: float, gaps: list[str]) -> str:
    if relevance >= 0.6 and len(gaps) <= 2:
        return "advance_to_review"
    if relevance >= 0.4:
        return "hold_for_clarification"
    return "needs_more_evidence"


class OfflineAIProvider:
    """Deterministic, rule-based analyzer used when no OpenAI key is configured."""

    provider_name = "offline"
    model_name = "rules-v1"

    def analyze(self, payload: ApplicationPayload) -> AnalysisOutcome:
        combined = _normalise(
            f"{payload.technical_background} {payload.project_experience} {payload.motivation}"
        )
        matched = _match_skills(combined)
        track = TRACKS[payload.track]
        covered = [key for key in track.core_skills if any(skill.key == key for skill in matched)]
        missing = [key for key in track.core_skills if key not in covered]
        projects = _projects(payload)
        experience = _experience_items(payload, projects)
        quantified = bool(QUANTIFIED_RE.search(combined))
        relevance = _track_relevance(payload, matched)
        strengths = _strengths(payload, matched, covered, quantified)
        gaps = _gaps(payload, covered, quantified)
        questions = _questions(payload, matched, covered, missing)
        recommendation = _recommendation(relevance, gaps)

        skill_labels = [SKILL_BY_KEY[key].label for key in covered]
        skill_labels += [skill.label for skill in matched if skill.key not in track.core_skills]
        top = ", ".join(skill_labels[:3]) if skill_labels else "no recognised technical skills"

        summary = (
            f"{payload.full_name.split()[0]} applies for {track.label} from {payload.university} "
            f"({payload.major}, class of {payload.graduation_year}) and is based in {payload.city}. "
            f"The written answers show {len(matched)} recognised skills, including {top}. "
            f"Availability is {payload.weekly_hours} hours per week. "
            f"Track relevance scores {relevance:.2f}, which points to "
            f"{RECOMMENDATION_TEXT[recommendation]}."
        )

        result = AnalysisResult(
            applicant_summary=summary,
            technical_skills=sorted({skill.label for skill in matched}),
            relevant_experience=experience,
            strengths=strengths,
            skill_gaps=gaps,
            track_relevance=relevance,
            suggested_interview_questions=questions,
            review_recommendation=recommendation,
        )
        return AnalysisOutcome(result=result, provider=self.provider_name, model=self.model_name, attempts=1)

    def summarize_report(self, metrics: dict[str, Any]) -> str:
        """Write the weekly management narrative from the computed metrics."""
        by_status: dict[str, int] = metrics.get("applications_by_status", {})
        by_track: dict[str, int] = metrics.get("applications_by_track", {})
        top_track = max(by_track.items(), key=lambda item: item[1]) if by_track else ("n/a", 0)
        busiest_status = max(by_status.items(), key=lambda item: item[1]) if by_status else ("n/a", 0)
        lines = [
            (
                f"{metrics.get('applications_total', 0)} applications are on record and "
                f"{metrics.get('applications_new_this_week', 0)} arrived this week. "
                f"{track_label(top_track[0])} leads with {top_track[1]} applications."
            ),
            (
                f"Most applications currently sit at {busiest_status[0].replace('_', ' ')} "
                f"({busiest_status[1]} applications) and {metrics.get('review_backlog', 0)} "
                f"applications are waiting for a first review."
            ),
            (
                f"Shortlisting reached {metrics.get('shortlist_rate', 0):.0%} of applications and "
                f"acceptance {metrics.get('acceptance_rate', 0):.0%}. These remain human decisions; "
                f"the AI analyzer only recommends."
            ),
            (
                f"{metrics.get('students_active', 0)} students are active and "
                f"{metrics.get('students_inactive', 0)} have gone quiet for more than seven days. "
                f"Attendance sits at {metrics.get('attendance_rate', 0):.0%}, assignment submission "
                f"at {metrics.get('assignment_submission_rate', 0):.0%}, and "
                f"{metrics.get('assignments_overdue', 0)} assignments are overdue."
            ),
            (
                f"Average progress across active students is "
                f"{metrics.get('average_progress_percent', 0):.1f} percent. "
                f"{metrics.get('emails_sent_this_week', 0)} emails went out this week and "
                f"{metrics.get('workflow_failures_this_week', 0)} workflow runs failed."
            ),
        ]
        return " ".join(lines)
