"""The web chat's fixed rules: what counts as small talk, how follow-ups are read, what is declined."""

from unittest.mock import patch

import pytest

from shelby import public_chat
from shelby.prompts import ABSTAIN_HINT, IMAGE_REPLY, SMALL_TALK_REPLY

GOOD = {"answer": "Fact. [r.pdf p.1]", "abstained": False, "citations": [{"source": "r.pdf"}],
        "llm": {"model": "m"}}
NONE = {"answer": "I don't have that in the loaded documents.", "abstained": True, "citations": []}


def user(text):
    return {"role": "user", "content": text}


def run(messages, result=GOOD, visibility=("public",)):
    calls = []

    def fake(question, visibility=None, **_):
        calls.append((question, visibility))
        return result

    with patch.object(public_chat, "answer", fake):
        return public_chat.respond(messages, visibility), calls


@pytest.mark.parametrize("text", [
    "hi", "Hello!", "hey there", "Hey Shelby", "thanks", "Thank you!!", "good morning",
    "what can you do?", "Who are you", "help",
])
def test_greetings_and_meta_questions_get_the_fixed_reply(text):
    reply, calls = run([user(text)])
    assert reply.text == SMALL_TALK_REPLY and reply.kind == "small_talk" and calls == []


@pytest.mark.parametrize("text", [
    "hi, what is NERC CIP?", "help me understand FPL's storm plan",
    "what can you tell me about nuclear plants", "who are the regulators",
])
def test_real_questions_that_start_like_small_talk_are_searched(text):
    reply, calls = run([user(text)])
    assert reply.kind == "answer" and len(calls) == 1


def test_an_answer_carries_its_citations_and_model():
    reply, _ = run([user("How does FPL prepare for storms?")])
    assert reply.kind == "answer" and reply.grounded and not reply.abstained
    assert reply.citations == [{"source": "r.pdf"}] and reply.model == "m"


def test_abstention_adds_a_pointer_to_what_can_be_asked():
    reply, _ = run([user("What is the capital of France?")], result=NONE)
    assert reply.abstained and reply.text.endswith(ABSTAIN_HINT)
    assert reply.text.startswith("I don't have that in the loaded documents.")


def test_a_very_short_follow_up_is_read_with_the_previous_question():
    messages = [user("How does FPL prepare for hurricanes?"),
                {"role": "assistant", "content": "answer"}, user("and for floods?")]
    _, calls = run(messages)
    assert calls[0][0] == "How does FPL prepare for hurricanes? and for floods?"


def test_a_full_question_is_not_merged_with_the_previous_one():
    messages = [user("How does FPL prepare for hurricanes?"),
                {"role": "assistant", "content": "answer"}, user("How many customers does FPL serve?")]
    _, calls = run(messages)
    assert calls[0][0] == "How many customers does FPL serve?"


def test_a_huge_message_is_cut_before_searching():
    _, calls = run([user("storm " * 3000)])
    assert len(calls[0][0]) == public_chat.MAX_QUESTION_CHARS


def test_text_blocks_next_to_an_image_are_still_searched():
    content = [{"type": "image", "source": {}}, {"type": "text", "text": "What does FPL do about storms?"}]
    reply, calls = run([{"role": "user", "content": content}])
    assert reply.kind == "answer" and calls[0][0] == "What does FPL do about storms?"


def test_an_image_with_no_text_is_declined():
    reply, calls = run([{"role": "user", "content": [{"type": "image", "source": {}}]}])
    assert reply.text == IMAGE_REPLY and reply.kind == "image" and calls == []


def test_the_visibility_given_is_passed_through_unchanged():
    _, calls = run([user("a question about storms")], visibility=("public", "owner"))
    assert calls[0][1] == ["public", "owner"]


def test_no_user_message_gets_the_fixed_reply():
    reply, calls = run([{"role": "assistant", "content": "hi"}])
    assert reply.text == SMALL_TALK_REPLY and calls == []
