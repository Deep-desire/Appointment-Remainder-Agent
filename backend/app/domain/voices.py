"""The voices an agent can speak with: Deepgram Flux TTS."""

from typing import NamedTuple


class Voice(NamedTuple):
    id: str
    name: str
    accent: str
    style: str


def _v(name: str, language: str, accent: str, style: str) -> Voice:
    return Voice(f"flux-{name.lower()}-{language}", name, accent, style)


VOICES: dict[str, tuple[Voice, ...]] = {
    "en-IN": (
        _v("Rohan", "en", "Indian", "Professional"),
        _v("Priya", "en", "Indian", "Self-assured and empathetic"),
        _v("Meena", "en", "Indian", "Empathetic and professional"),
        _v("Naveen", "en", "Indian", "Articulate and well-informed"),
        _v("Deepak", "en", "Indian", "Professional"),
        _v("Hannah", "en", "American", "Natural and engaging"),
        _v("Alexis", "en", "American", "Confident and professional"),
        _v("Sienna", "en", "American", "Warm and friendly"),
        _v("Brooke", "en", "American", "Calm and polished"),
        _v("Cliff", "en", "American", "Conversational and grounded"),
        _v("Cole", "en", "American", "Energetic and direct"),
        _v("Kit", "en", "British", "Articulate"),
        _v("Gemma", "en", "British", "Cheerful and gentle"),
    ),
    "hi-IN": tuple(
        _v(name, "hi", "Hindi", "Natural")
        for name in (
            "Arjun", "Ajay", "Anjali", "Divya", "Jyoti", "Nikhil", "Pallavi", "Prachi",
            "Rahul", "Rajesh", "Ritu", "Shreya", "Sunita", "Vikram",
        )
    ),
}  # fmt: skip
# Hindi has a narrower speed range.
SPEEDS: dict[str, tuple[float, float]] = {"en-IN": (0.7, 1.3), "hi-IN": (0.85, 1.15)}
