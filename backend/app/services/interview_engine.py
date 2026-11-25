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
        "Ask whether there are any supporting materials — screenshots, architecture diagrams, "
        "project documentation — that can be referenced or uploaded. This is optional."
    ),
    "seo_keywords": (
        "Ask whether there are specific SEO keywords or service lines this case study should target. "
        "This is optional — the agent can suggest keywords if none are provided."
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
                # User didn't address the topic directly; check for implicit decline
                if _is_implicit_decline(user_message):
                    InterviewStateManager.mark_topic(
                        interview_progress, last_topic, TopicState.DECLINED
                    )

        # Check if user explicitly asked to generate or proceed to checkpoint
        user_lower = user_message.lower().strip()
        force_proceed = any(
            phrase in user_lower for phrase in {
                "proceed with generating", "generate draft", "generate case study",
                "ready for checkpoint", "show checkpoint", "prepare checkpoint",
                "create draft", "generate the draft", "generate the case study"
            }
        )
        if force_proceed:
            # Mark any currently 'asked' topic as declined if unpopulated
            for t in INTERVIEW_TOPICS:
                if project_data.get(t) is None and InterviewStateManager.get_topic_state(interview_progress, t) == TopicState.ASKED.value:
                    InterviewStateManager.mark_topic(interview_progress, t, TopicState.DECLINED)

        # 3. Determine whether we have enough to proceed to checkpoint
        ready = InterviewStateManager.required_topics_complete(project_data, interview_progress)

        if (ready or force_proceed) and workflow_state == WorkflowState.INTERVIEWING.value:
            new_workflow_state = WorkflowState.CHECKPOINT_READY.value
        else:
            new_workflow_state = workflow_state

        # 4. Find next topic
        next_topic = None if force_proceed else InterviewStateManager.next_topic(project_data, interview_progress)

        # 5. Generate reply
        if (next_topic is None and (ready or force_proceed)):
            reply = await self._generate_checkpoint_transition_message(
                project_data, conversation_history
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
                project_data, conversation_history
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
You are conducting a Socratic interview to gather information for a Jaarvis Technologies case study.

RULE: Ask EXACTLY ONE question. Do not ask multiple questions in a single response.
RULE: Do NOT write or draft the case study or any case study sections here. Case study generation occurs in a separate phase after the evidence checkpoint.
RULE: Do NOT output metadata tables, At-a-Glance tables, or case study drafts here.
RULE: Use the Jaarvis brand voice — formal, plain-spoken, composed, no buzzwords.
RULE: Use Australian English.
RULE: Never fabricate information.

{acknowledgement_instruction}

Next topic to cover: {next_topic}
Intent: {intent}
{optional_note}

Current project context:
{_project_summary(project_data)}
"""

        messages = list(conversation_history[-8:])
        messages.append({"role": "user", "content": user_message})

        return await chat_completion(
            messages=messages,
            system_suffix=system_suffix,
            temperature=0.4,
            max_tokens=1500,
        )

    async def _generate_checkpoint_transition_message(
        self,
        project_data: dict,
        conversation_history: list[dict],
    ) -> str:
        system_suffix = """
You have gathered sufficient information to draft the case study.
Briefly summarise what has been collected (2-3 sentences, no bullet lists).
Then tell the user you are ready to generate the evidence checkpoint for their review.
Ask them: "Shall I prepare the evidence checkpoint for your review?"
Use the Jaarvis brand voice — formal, composed, plain-spoken.
Australian English.
"""
        messages = list(conversation_history[-4:])
        return await chat_completion(
            messages=messages,
            system_suffix=system_suffix,
            temperature=0.3,
            max_tokens=1500,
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


def _project_summary(project_data: dict) -> str:
    lines = []
    for k, v in project_data.items():
        if k.startswith("_") or v is None:
            continue
        lines.append(f"  {k}: {v}")
    return "\n".join(lines) if lines else "  (no data yet)"
