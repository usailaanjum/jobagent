"""
claude_api.py: the one place this project talks to Claude.

Every feature (job analysis now; resume tailoring and interview prep later) calls
ask_claude() with three things:
  1. instructions: the standing rules Claude should follow (called the "system prompt")
  2. prompt: the actual content to work on, like a job posting or your profile
  3. answer_shape: a Pydantic class listing the fields Claude's answer must have
and gets back a filled-in copy of that class.
"""

# ---------------------------------------------------------------------------
# Imports: code from Python itself and from the packages we installed
# ---------------------------------------------------------------------------

import os                   # built into Python: reads environment variables (like your API key)
from typing import TypeVar  # built into Python: flexible type hints (see "Answer" below)

import anthropic                                 # Anthropic's official package for calling Claude
from dotenv import load_dotenv                   # python-dotenv: loads settings from a .env file
from pydantic import BaseModel, ValidationError  # pydantic: describes and checks data shapes

# Read the .env file and copy its values (your ANTHROPIC_API_KEY) into the environment,
# which is where the anthropic package looks for the key.
load_dotenv()


# ---------------------------------------------------------------------------
# Settings: change these to adjust how Claude behaves
# ---------------------------------------------------------------------------
# Names in ALL_CAPS are "constants": values set once that never change while the
# program runs. Keeping them at the top makes them easy to find and tweak.

# Which Claude model answers. If you switch models, update the prices below too.
MODEL = "claude-opus-5-5"

# How much effort Claude puts in: low | medium | high | xhigh | max.
# Higher is more thorough, but slower and more expensive.
EFFORT = "medium"

# The most "tokens" Claude may write in one reply, counting its thinking and its answer.
# A token is a small chunk of text, roughly 3/4 of a word. This is only a ceiling:
# you pay for the tokens actually used, not for the limit.
MAX_TOKENS = 64000

# US dollars per million tokens for MODEL, used only to print a cost estimate.
# Input = what we send to Claude. Output = what Claude writes back, including its thinking.
INPUT_PRICE, OUTPUT_PRICE = 4.00, 20.00

# The client is the object that sends requests to Anthropic's servers.
# It's created once here and reused for every request.
client = anthropic.Anthropic()

# "Answer" is a placeholder type for the type hints in ask_claude. It stands for
# "some Pydantic class" and links the input to the output: pass in JobRequirements
# and your code editor knows you'll get a JobRequirements back.
Answer = TypeVar("Answer", bound=BaseModel)


# ---------------------------------------------------------------------------
# Our own error type
# ---------------------------------------------------------------------------

class ClaudeError(Exception):
    """Something went wrong talking to Claude. The message says what to do about it."""
    # "(Exception)" makes this a kind of Python error, so it can be raised and caught
    # like any other. Having our own type lets the rest of the program catch *our*
    # problems and show a friendly message, while real bugs still show up as bugs.


# ---------------------------------------------------------------------------
# Ask Claude something and get a structured answer back
# ---------------------------------------------------------------------------

def ask_claude(instructions: str, prompt: str, answer_shape: type[Answer]) -> Answer:
    """Send one request to Claude and return its answer as an instance of answer_shape.

    instructions: the standing rules for Claude (the "system prompt")
    prompt:       the content to work on (the "user message")
    answer_shape: a Pydantic class, such as JobRequirements, listing the answer's fields
    """

    # --- 1. Check there's an API key before doing anything else ---
    # os.environ holds the environment variables. .get() returns None when the key is
    # missing, and "not None" is True, so this catches a missing or empty key.
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise ClaudeError("No API key found. Copy .env.example to a file named .env and paste your key into it.")

    # --- 2. Send the request ---
    # "try" means: run this code, and if one of the errors named under "except" happens,
    # jump to that block instead of crashing.
    try:
        # This sends the request and streams Claude's reply back piece by piece, which
        # stops long replies from hitting a network timeout. ("beta" is in the name
        # because the fallbacks option further down is a beta feature.)
        # "with ... as stream:" makes sure the connection is closed once we're done.
        with client.beta.messages.stream(
            model=MODEL,            # which Claude model answers
            max_tokens=MAX_TOKENS,  # the most tokens Claude may write
            system=instructions,    # the system prompt: rules Claude follows for this reply
            # The conversation so far: one message from the "user", which is us.
            messages=[{"role": "user", "content": prompt}],
            # Let Claude think before it answers. "adaptive" means Claude decides how much
            # thinking the task needs. Thinking is billed as output tokens.
            thinking={"type": "adaptive"},
            output_config={
                "effort": EFFORT,
                # Structured output: Claude's answer is guaranteed to be JSON with exactly
                # the fields in answer_shape. transform_schema() converts the Pydantic class
                # into a JSON schema, a description of those fields the API understands.
                "format": {"type": "json_schema", "schema": anthropic.transform_schema(answer_shape)},
            },
            # Safety net: if a safety filter wrongly flags a request (possible with, say,
            # security or biotech job postings), retry it on another Claude model instead
            # of failing. "betas" switches the feature on; "fallbacks" configures it.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            # Wait for the whole reply to arrive, then keep the finished message.
            response = stream.get_final_message()

    # Turn the most common API errors into plain-English messages.
    except anthropic.AuthenticationError:
        # The server didn't accept the API key, for example because of a typo.
        raise ClaudeError("Your API key was rejected. Check ANTHROPIC_API_KEY in your .env file.")
    except anthropic.APIConnectionError:
        # We couldn't reach Anthropic's servers at all, for example with no internet.
        raise ClaudeError("Couldn't reach the Anthropic API. Check your internet connection.")
    except anthropic.APIStatusError as e:
        # Any other error the server reported, such as "credit balance is too low".
        # "as e" keeps the error in a variable named e so we can show its message.
        raise ClaudeError(f"The Anthropic API returned an error: {e.message}")

    # --- 3. Check why Claude stopped writing ---
    # stop_reason says how the reply ended. "end_turn" means Claude finished normally;
    # the two cases below mean the answer is missing or incomplete.
    if response.stop_reason == "refusal":
        # A safety filter declined the request and the fallback couldn't rescue it.
        # "A if condition else B" picks A when the condition is true, otherwise B.
        reason = response.stop_details.explanation if response.stop_details else None
        raise ClaudeError(f"Claude declined this request. {reason or ''}".strip())
    if response.stop_reason == "max_tokens":
        # Claude hit the MAX_TOKENS ceiling before finishing, so the answer is cut off.
        raise ClaudeError("Claude's answer was cut off. Raise MAX_TOKENS in claude_api.py and try again.")

    # --- 4. Print how many tokens this request used and roughly what it cost ---
    usage = response.usage
    # Tokens times price per million, divided by a million. The underscores in
    # 1_000_000 are only there to make the number easier to read.
    cost = (usage.input_tokens * INPUT_PRICE + usage.output_tokens * OUTPUT_PRICE) / 1_000_000
    # In an f-string, anything inside {} gets filled in. ":," adds thousands separators
    # (1,234) and ":.2f" rounds to 2 decimal places (0.09).
    print(f"  done: {usage.input_tokens:,} tokens in, {usage.output_tokens:,} out (about ${cost:.2f})")

    # --- 5. Pull out Claude's answer and turn it into a Python object ---
    # response.content is a list of "blocks": Claude's thinking comes first, then the text
    # answer. We want the last text block, because if the fallback kicked in, an earlier
    # text block can hold the first model's unfinished attempt. So this walks the list
    # backwards (reversed) and keeps the first text block it meets.
    # next(..., "") gives back "" if there's no text block at all.
    answer = next((block.text for block in reversed(response.content) if block.type == "text"), "")
    try:
        # Check the JSON against answer_shape and build an object from it. With
        # JobRequirements, for example, you can then write job.job_title.
        return answer_shape.model_validate_json(answer)
    except ValidationError:
        # Rare, since structured output guarantees the format, but just in case.
        raise ClaudeError("Claude's answer wasn't in the expected format. Try running it again.")
