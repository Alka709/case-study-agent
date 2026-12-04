"""Conversational interview engine.

Orchestrates the adaptive interview:
1. Extract information from the user's message.
2. Update structured project state.
3. Determine the next question.
4. Generate a natural, single-question response.

One question at a time, context-aware, never repeating.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

from app.services.extraction import extract_information
from app.services.interview_state import (
    INTERVIEW_TOPICS,
    OPTIONAL_TOPICS,
    InterviewStateManager,
    TopicState,
    default_interview_progress,
    default_project_data,
)
from app.services.llm_client import chat_completion
from app.services.workflow import WorkflowState

logger = logging.getLogger(__name__)

# Human-readable topic prompts used as LLM guidance for question generation.
# The LLM generates the actual question text; these are intent descriptions.
TOPIC_INTENTS: dict[str, str] = {
    "project_name": "Ask for the working title or name of the project.",
    "target_audience": (
        "Ask who the case study is intended for — whether it targets founders/owners "
        "who care about speed and capital efficiency, or operations/IT leaders who care "
        "about reliability and ROI."
    ),
    "client_name": (
        "Ask for the client's name or whether to use an anonymised descriptor "
        "such as 'Melbourne Logistics Firm'."
    ),
    "client_industry": "Ask what industry the client operates in.",
    "client_geography": "Ask where the client is based (city, region, country).",
    "client_naming_permission": (
        "Ask whether the client has given permission to be named publicly in the case study, "
        "or whether they should remain anonymous."
    ),
    "business_challenge": (
        "Ask about the core business problem or operational challenge the client faced "
        "before Jaarvis was engaged. Encourage specifics over vague descriptions."
    ),
    "existing_processes": (
        "Ask what existing systems, tools or manual processes were in place before the project."
    ),
    "operational_consequences": (
        "Ask what the commercial or operational consequences were if the problem had remained unsolved."
    ),
    "discovery_advice": (
        "Ask whether Jaarvis provided specific recommendations or advice during a discovery phase "
        "before implementation began. This is optional — if no such advice was given, that is fine."
    ),
    "alternatives_considered": (
        "Ask whether any alternative approaches or platforms were considered, "
        "and why the final solution was selected over them. This is optional."
    ),
    "solution_description": (
        "Ask what Jaarvis actually designed, built, or implemented for the client."
    ),
    "key_functionalities": (
        "Ask about the specific features, modules, or components that were delivered."
    ),
    "tech_stack": (
        "Ask about the technologies, platforms, integrations, and tools used in the solution."
    ),
    "results_quantitative": (
        "Ask about measurable, quantifiable outcomes — percentages, time savings, cost reductions, ROI. "
        "If no specific metrics are available, that is acceptable."
    ),
    "results_qualitative": (
        "Ask about qualitative improvements — workflow improvements, team feedback, "
        "reliability gains, or strategic outcomes."
    ),
    "client_feedback": (
        "Ask whether there is an approved client testimonial or quote that can be used. This is optional."
    ),
    "supporting_materials": (
        "Ask whether there is any additional project context, detail, or content the user wants "
        "included in the case study draft that has not been asked about yet. "
        "Do NOT ask for screenshots, diagrams, or document uploads. This is optional."
    ),
    "seo_keywords": (
        "Do NOT ask generically 'Are there any SEO keywords you want to target?'. "
        "Instead, look at the client's industry, solution, and location already collected, suggest 2–3 concrete "
        "primary and secondary keyword examples tailored to this exact project (e.g. a main service/solution "
        "phrase plus a secondary capability or region phrase), and invite the user to confirm those examples, "
        "adjust them, or share their own target keywords. This is optional."
    ),
}


class InterviewEngine:
    """Stateless engine — all state lives in the dicts passed in."""

    # -----------------------------------------------------------------
    # Main entry point
    # -----------------------------------------------------------------

    async def process_message(
        self,
        user_message: str,
        project_data: dict,
        interview_progress: dict,
        conversation_history: list[dict],
        last_question: Optional[str],
        last_topic: Optional[str],
        workflow_state: str,
    ) -> dict:
        """Process a user message and return the updated state plus a reply.

        Returns:
            {
                "reply": str,
                "project_data": dict (updated),
                "interview_progress": dict (updated),
                "new_workflow_state": str,
                "last_question": str,
                "last_topic": str,
            }
        """
        # 1. Extract information from the user's message
        updates = await extract_information(
            user_message=user_message,
            previous_question=last_question or "",
            existing_project_data=project_data,
            recent_history=conversation_history,
        )

        # 2. Apply updates to project data and mark topics completed
        updated_fields = InterviewStateManager.apply_updates(
            project_data, interview_progress, _clean_updates(updates)
        )

        # Handle declined fields (value == "__declined__")
        for field, value in updates.items():
            if value == "__declined__" and field in INTERVIEW_TOPICS:
                InterviewStateManager.mark_topic(
                    interview_progress, field, TopicState.DECLINED
                )

        # Fallback: if the last question was about project_name and extraction missed it,
        # assign the raw message directly — but only when it is a short phrase that is
        # not a decline/skip signal and not an overly long explanatory sentence.
        if (
            last_topic == "project_name"
            and project_data.get("project_name") is None
            and "project_name" not in updated_fields
            and not _is_implicit_decline(user_message)
            and len(user_message.strip()) <= 60
            and updates.get("project_name") != "__declined__"
        ):
            InterviewStateManager.set_field(
                project_data, "project_name", user_message.strip(), source="user"
            )
            InterviewStateManager.mark_topic(
                interview_progress, "project_name", TopicState.COMPLETED
            )
            updated_fields.append("project_name")
            logger.debug(
                "project_name fallback applied: set directly from raw user message."
            )

        # Mark last_topic as asked if it was just the previous question
        if last_topic:
            current_state = InterviewStateManager.get_topic_state(
                interview_progress, last_topic
            )
            if current_state == TopicState.ASKED.value and last_topic in updated_fields:
                pass  # Already marked completed by apply_updates
            elif current_state == TopicState.ASKED.value and last_topic not in updated_fields:
                # User didn't populate the topic; handle implicit or conversational declines
                if _is_implicit_decline(user_message):
                    InterviewStateManager.mark_topic(
                        interview_progress, last_topic, TopicState.DECLINED
                    )
                elif (
                    last_topic in OPTIONAL_TOPICS
                    and not user_message.strip().endswith("?")
                ):
                    # Optional topics are asked at most once unless the user asks a clarifying question;
                    # declarative answers (e.g. "focused purely on delivery") resolve to declined.
                    InterviewStateManager.mark_topic(
                        interview_progress, last_topic, TopicState.DECLINED
                    )
                elif (
                    last_topic == "results_qualitative"
                    and project_data.get("results_quantitative") is not None
                    and updated_fields
                ):
                    # Conversation moved onto another topic after quantitative results were captured
                    InterviewStateManager.mark_topic(
                        interview_progress, last_topic, TopicState.DECLINED
                    )

        # Proceed to checkpoint via semantic extraction (_proceed_to_checkpoint)
        # or an explicit affirmative/command signal.
        user_lower = user_message.lower().strip()
        user_clean = user_lower.rstrip(".,!?")
        last_q_lower = (last_question or "").lower()
        asked_to_proceed = any(
            marker in last_q_lower for marker in (
                "proceed with generating", "generate the full draft",
                "prepare the evidence checkpoint", "proceed to checkpoint",
            )
        )
        affirmative_reply = user_clean in {"yes", "yes please", "proceed", "go ahead", "sure", "ok", "okay", "confirm"}

        force_proceed = (
            bool(updates.get("_proceed_to_checkpoint") is True)
            or (asked_to_proceed and affirmative_reply)
            or any(
                phrase in user_lower for phrase in {
                    "proceed with generating", "generate draft", "generate case study",
                    "ready for checkpoint", "show checkpoint", "prepare checkpoint",
                    "create draft", "generate the draft", "generate the case study",
                    "skip to checkpoint", "go to checkpoint", "move to checkpoint",
                    "proceed to checkpoint",
                }
            )
        )
        if force_proceed:
            # Mark asked topics declined; if core challenge+solution already exist,
            # also mark remaining unasked topics declined so checkpoint is ready to confirm.
            has_core_story = bool(
                project_data.get("business_challenge") and project_data.get("solution_description")
            )
            for t in INTERVIEW_TOPICS:
                if project_data.get(t) is None:
                    state = InterviewStateManager.get_topic_state(interview_progress, t)
                    if state == TopicState.ASKED.value or (has_core_story and state == TopicState.NOT_STARTED.value):
                        InterviewStateManager.mark_topic(interview_progress, t, TopicState.DECLINED)

        # 3. Determine next topic & whether we are ready to proceed to checkpoint
        ready = InterviewStateManager.required_topics_complete(project_data, interview_progress)
        next_topic = None if force_proceed else InterviewStateManager.next_topic(project_data, interview_progress)

        # Only transition to CHECKPOINT_READY once there are no remaining interview topics
        # (or the user explicitly asked to proceed). Never silently flip state mid-interview
        # while still asking optional questions.
        if (next_topic is None and (ready or force_proceed)) and workflow_state == WorkflowState.INTERVIEWING.value:
            new_workflow_state = WorkflowState.CHECKPOINT_READY.value
        else:
            new_workflow_state = workflow_state

        # 4. Generate reply
        if (next_topic is None and (ready or force_proceed)):
            reply = await self._generate_checkpoint_transition_message(
                project_data, conversation_history, user_message=user_message
            )
            last_q = reply
            last_t = None
            new_workflow_state = WorkflowState.CHECKPOINT_READY.value
        elif next_topic:
            InterviewStateManager.mark_topic(
                interview_progress, next_topic, TopicState.ASKED
            )
            interview_progress["last_topic"] = next_topic
            reply = await self._generate_question(
                next_topic=next_topic,
                updated_fields=updated_fields,
                user_message=user_message,
                project_data=project_data,
                conversation_history=conversation_history,
            )
            last_q = reply
            last_t = next_topic
        else:
            # All topics done — transition message
            reply = await self._generate_checkpoint_transition_message(
                project_data, conversation_history, user_message=user_message
            )
            last_q = reply
            last_t = None
            new_workflow_state = WorkflowState.CHECKPOINT_READY.value

        return {
            "reply": reply,
            "project_data": project_data,
            "interview_progress": interview_progress,
            "new_workflow_state": new_workflow_state,
            "last_question": last_q,
            "last_topic": last_t,
        }

    # -----------------------------------------------------------------
    # Question generation
    # -----------------------------------------------------------------

    async def _generate_question(
        self,
        next_topic: str,
        updated_fields: list[str],
        user_message: str,
        project_data: dict,
        conversation_history: list[dict],
    ) -> str:
        intent = TOPIC_INTENTS.get(next_topic, f"Ask about {next_topic}.")
        is_optional = next_topic in OPTIONAL_TOPICS

        acknowledgement_instruction = ""
        if updated_fields:
            field_list = ", ".join(updated_fields[:3])
            acknowledgement_instruction = (
                f"Briefly acknowledge the information just captured ({field_list}), "
                "then ask the next question. Keep the acknowledgement to one short sentence."
            )

        optional_note = ""
        if is_optional:
            optional_note = (
                "This is an optional topic. If the user does not have this information "
                "or it does not apply, accept that and move on."
            )

        system_suffix = f"""
You are conducting Phase 1 (Socratic Interview) to gather information for a Jaarvis Technologies case study.

ROLE BOUNDARY:
- Your ONLY task in this reply is to ask EXACTLY ONE plain-prose question strictly about the assigned Next topic ({next_topic}).
- NEVER tell the user that all information is collected, ask "shall we proceed with what we have", or instruct them to click a UI button — the backend advances to the Checkpoint automatically once topics complete.
- Evidence Checkpoints, project overviews/recaps, and case study drafts are generated separately by the workflow UI after the interview completes — NEVER generate them, or any Markdown headings (# / ## / ### / ####), bulleted summaries, tables, approval prompts, JSON-LD, or visual briefs, in your conversational reply.
- Use the Jaarvis brand voice — formal, plain-spoken, composed, no buzzwords. Use Australian English and never fabricate information.

{acknowledgement_instruction}

Next topic to cover: {next_topic}
Intent: {intent}
{optional_note}

Current project context:
{_project_summary(project_data)}
"""

        messages = list(conversation_history[-8:])
        messages.append({"role": "user", "content": user_message})

        reply = await chat_completion(
            messages=messages,
            system_suffix=system_suffix,
            temperature=0.4,
            max_tokens=1500,
            prompt_mode="interview",
        )

        if _looks_like_phase_leak(reply):
            logger.warning(
                "Interview reply leaked Phase 2/3 content for topic '%s'; returning focused fallback question.",
                next_topic,
            )
            return _fallback_question_for_topic(next_topic, updated_fields)

        return reply

    async def _generate_checkpoint_transition_message(
        self,
        project_data: dict,
        conversation_history: list[dict],
        user_message: str = "",
    ) -> str:
        system_suffix = """
You have gathered sufficient information to draft the case study.
Briefly summarise what has been collected in 2-3 plain-prose sentences (no Markdown headings, bullet lists, or tables — the structured Evidence Checkpoint is rendered separately by the UI panel).
Then tell the user you are ready to generate the evidence checkpoint for their review.
Ask them: "Shall I prepare the evidence checkpoint for your review?"
Use the Jaarvis brand voice — formal, composed, plain-spoken.
Australian English.
"""
        messages = list(conversation_history[-4:])
        messages.append({
            "role": "user",
            "content": user_message.strip() if user_message and user_message.strip() else "Please proceed.",
        })
        return await chat_completion(
            messages=messages,
            system_suffix=system_suffix,
            temperature=0.3,
            max_tokens=1500,
            prompt_mode="interview",
        )

    # -----------------------------------------------------------------
    # Initial greeting
    # -----------------------------------------------------------------

    async def generate_greeting(self) -> str:
        system_suffix = """
You are starting a new case study interview session for Jaarvis Technologies.
Introduce yourself briefly as the Jaarvis case study assistant.
Explain that you will ask one question at a time to gather the information needed.
Then ask the first question: what is the working name or title of the project?
Use the Jaarvis brand voice — formal, composed, direct, plain-spoken.
Australian English. No exclamation marks.
"""
        return await chat_completion(
            messages=[{"role": "user", "content": "Please introduce yourself and start the interview."}],
            system_suffix=system_suffix,
            temperature=0.4,
            max_tokens=1500,
            prompt_mode="interview",
        )


# -----------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------

def _clean_updates(raw: dict) -> dict:
    """Remove __declined__ sentinel and None values before applying."""
    return {
        k: v
        for k, v in raw.items()
        if v is not None and v != "__declined__"
    }


def _is_implicit_decline(message: str) -> bool:
    """Heuristic: return True if the message implies the user is declining/skipping/moving on."""
    lower = message.lower().strip().rstrip(".,!?")
    decline_signals = {
        "no", "none", "n/a", "not applicable", "skip", "don't have",
        "do not have", "doesn't apply", "does not apply", "not relevant",
        "not sure", "not available", "unsure", "unknown", "next",
        "next step", "pass", "skip question", "proceed", "move on",
        "undecided", "tbd", "to be decided", "haven't decided",
        "have not decided", "not decided", "pending", "later",
    }
    return lower in decline_signals or any(lower.startswith(signal + " ") for signal in decline_signals)


_FALLBACK_QUESTIONS: dict[str, str] = {
    "project_name": "What is the working name or title of the project?",
    "target_audience": "Who is the primary intended audience for this case study (for example, founders/owners or operations and IT leaders)?",
    "client_name": "What is the client's name, or would you prefer to use an anonymised descriptor?",
    "client_industry": "What specific industry sector does the client operate within?",
    "client_geography": "Where is the client based (city, region, or country)?",
    "client_naming_permission": "Has the client given permission to be named publicly, or should they remain anonymous?",
    "business_challenge": "What core business problem or operational bottleneck was the client facing before Jaarvis became involved?",
    "existing_processes": "What existing systems, tools, or manual processes were in place before this solution?",
    "operational_consequences": "What would have been the commercial or operational consequences if this problem had remained unsolved?",
    "discovery_advice": "Did Jaarvis provide any specific recommendations or upfront advice during discovery before implementation began?",
    "alternatives_considered": "Were any alternative platforms or approaches considered, and why was this solution selected?",
    "solution_description": "What did Jaarvis actually design, build, or implement for the client?",
    "key_functionalities": "Which specific features, modules, or workflows were delivered as part of the solution?",
    "tech_stack": "What technologies, platforms, integrations, or tools were used to build the solution?",
    "seo_keywords": "Based on the solution and industry you shared, target keywords might look like a core service phrase (e.g. 'custom software development') alongside a specific capability or region phrase—which primary and secondary SEO keywords would you like to target, or would you like to use suggestions like those?",
    "results_quantitative": "Are there any measurable, quantifiable outcomes or metrics resulting from the solution?",
    "results_qualitative": "Could you share any qualitative improvements—such as faster workflows, reliability gains, or team feedback—resulting from the solution?",
    "client_feedback": "Is there an approved client quote or testimonial we can include, or should we omit it?",
    "supporting_materials": "Is there any additional content or project detail you would like included in the draft that we have not covered yet?",
}


def _looks_like_phase_leak(reply: str) -> bool:
    """Detect if an interview turn leaked a structured checkpoint, recap, or draft."""
    if not reply or not reply.strip():
        return True
    stripped = reply.lstrip()
    # Single interview questions never contain Markdown headings (#, ##, ###, ####)
    if re.search(r"^\s*#{1,4}\s+", stripped, re.MULTILINE):
        return True
    lower = stripped.lower()
    leak_markers = (
        "would you like me to proceed with generating",
        "collected sufficient context to draft",
        "shall i prepare the evidence checkpoint",
        "evidence checkpoint",
    )
    return any(marker in lower for marker in leak_markers)


def _fallback_question_for_topic(next_topic: str, updated_fields: list[str]) -> str:
    question = _FALLBACK_QUESTIONS.get(next_topic, f"Could you share details on {next_topic.replace('_', ' ')}?")
    if updated_fields:
        return f"Thank you for sharing those details. {question}"
    return question


def _project_summary(project_data: dict) -> str:
    lines = []
    for k, v in project_data.items():
        if k.startswith("_") or v is None:
            continue
        lines.append(f"  {k}: {v}")
    return "\n".join(lines) if lines else "  (no data yet)"
