"""The one place this project talks to Claude.

Every feature (job analysis now; resume tailoring and interview prep later) calls
ask_claude() with instructions, the content to work on, and a Pydantic model that
describes the shape of the answer it wants back.
"""

import os
from typing import TypeVar

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

load_dotenv()  # reads ANTHROPIC_API_KEY from the .env file

MODEL = "claude-opus-5-5"
EFFORT = "medium"  # low | medium | high | xhigh | max: higher is more thorough, slower and pricier
MAX_TOKENS = 64000  # ceiling on Claude's thinking + answer; you only pay for what's used
INPUT_PRICE, OUTPUT_PRICE = 4.00, 20.00  # US$ per million tokens for MODEL, for the cost estimate

client = anthropic.Anthropic()

Answer = TypeVar("Answer", bound=BaseModel)


class ClaudeError(Exception):
    """Something went wrong talking to Claude. The message says what to do about it."""


def ask_claude(instructions: str, prompt: str, answer_shape: type[Answer]) -> Answer:
    """Send one request to Claude and return its answer as an instance of answer_shape."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise ClaudeError("No API key found. Copy .env.example to a file named .env and paste your key into it.")

    try:
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=instructions,
            messages=[{"role": "user", "content": prompt}],
            thinking={"type": "adaptive"},  # Claude decides how much to think before answering
            output_config={
                "effort": EFFORT,
                # Structured output: the answer is guaranteed to be JSON matching answer_shape.
                "format": {"type": "json_schema", "schema": anthropic.transform_schema(answer_shape)},
            },
            # If a safety filter wrongly flags a request (possible with, say, security or
            # biotech postings), retry it on another Claude model instead of failing.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            response = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise ClaudeError("Your API key was rejected. Check ANTHROPIC_API_KEY in your .env file.")
    except anthropic.APIConnectionError:
        raise ClaudeError("Couldn't reach the Anthropic API. Check your internet connection.")
    except anthropic.APIStatusError as e:
        raise ClaudeError(f"The Anthropic API returned an error: {e.message}")

    if response.stop_reason == "refusal":
        reason = response.stop_details.explanation if response.stop_details else None
        raise ClaudeError(f"Claude declined this request. {reason or ''}".strip())
    if response.stop_reason == "max_tokens":
        raise ClaudeError("Claude's answer was cut off. Raise MAX_TOKENS in claude_api.py and try again.")

    usage = response.usage
    cost = (usage.input_tokens * INPUT_PRICE + usage.output_tokens * OUTPUT_PRICE) / 1_000_000
    print(f"  done: {usage.input_tokens:,} tokens in, {usage.output_tokens:,} out (about ${cost:.2f})")

    # The answer is the last text block; anything before it is Claude's thinking.
    answer = next((block.text for block in reversed(response.content) if block.type == "text"), "")
    try:
        return answer_shape.model_validate_json(answer)
    except ValidationError:
        raise ClaudeError("Claude's answer wasn't in the expected format. Try running it again.")
