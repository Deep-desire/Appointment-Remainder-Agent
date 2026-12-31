"""Ready-made starting points for an agent."""

from typing import NamedTuple

from app.domain.agents import CANCEL, CONFIRM, FAQS, RESCHEDULE, AgentDraft, compile_instructions

_BOOKING = (CONFIRM, RESCHEDULE, CANCEL)
_HELLO = "Hello, this is {business}. Am I speaking with {customer_name}?"


class Preset(NamedTuple):
    id: str
    title: str
    agent: AgentDraft


def _preset(
    ident: str,
    title: str,
    role: str,
    description: str,
    objective: str,
    capabilities: tuple[str, ...],
    greeting: str = _HELLO,
    tone: str = "professional",
) -> Preset:
    draft = AgentDraft.model_validate(
        {
            "name": f"{title} agent"[:50],
            "preset": ident,
            "role": role,
            "description": description,
            "objective": objective,
            "capabilities": capabilities,
            "greeting": greeting,
            "tone": tone,
        }
    )
    return Preset(ident, title, draft.model_copy(update={
        "instructions": compile_instructions(draft)
    }))  # fmt: skip


PRESETS: tuple[Preset, ...] = (
    _preset(
        "reminder",
        "Appointment Reminder",
        "an appointment coordinator",
        "Reminds customers of an upcoming appointment and gets it confirmed.",
        "Remind the customer of their appointment and get it confirmed, moved or cancelled.",
        (FAQS, *_BOOKING),
    ),
    _preset(
        "rescheduling",
        "Appointment Rescheduling",
        "a scheduling assistant",
        "Helps a customer find a better time.",
        "Find a time that suits the customer and move the appointment to it.",
        (FAQS, RESCHEDULE, CANCEL),
    ),
    _preset(
        "follow_up",
        "Customer Follow-Up",
        "a customer relationship specialist",
        "Follows up with customers about appointments and open questions.",
        "Check that the customer is looked after and answer their remaining questions.",
        (FAQS, CONFIRM, "Collect customer information", "Create a support request"),
        tone="warm",
    ),
    _preset(
        "support",
        "Customer Support",
        "a support assistant",
        "Answers questions and passes on what needs a person.",
        "Answer the customer's questions and ask the team to call back when needed.",
        (FAQS, "Provide product information", "Create a support request"),
        greeting="Hello, thank you for calling {business}. How can I help you?",
        tone="empathetic",
    ),
    _preset(
        "receptionist",
        "Receptionist",
        "the front desk receptionist",
        "Takes incoming calls for the business.",
        "Greet callers, help with their booking and take messages for the team.",
        (FAQS, *_BOOKING, "Collect customer information"),
        greeting="Hello, thank you for calling {business}. How can I help you?",
        tone="friendly",
    ),
    _preset(
        "survey",
        "Survey and Feedback",
        "a feedback collector",
        "Asks a few short questions about a visit.",
        "Collect short, honest feedback and pass any complaint to the team.",
        ("Collect customer information", "Create a support request"),
        tone="friendly",
    ),
    _preset(
        "leads",
        "Lead Qualification",
        "a lead qualification assistant",
        "Finds out what a new enquiry needs.",
        "Learn what the person needs and ask the team to follow up with the promising ones.",
        (FAQS, "Qualify leads", "Handle objections", "Collect customer information"),
        tone="consultative",
    ),
    Preset("custom", "Custom Purpose", AgentDraft(name="New agent", greeting=_HELLO)),
)
