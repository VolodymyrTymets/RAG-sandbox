"""The text every prompt sends to a model stays as it was. Task: RAG-7.5 (ADR-154); non-negotiable P2.

Each case of `RenderedPrompts` is compared with its file in `golden_prompts/`, which was written from the app's own strings before RAG-7.5
moved them to `app/prompt/` and was not changed by that move. A reworded prompt, or a changed label in the code that assembles one, fails here
and names the case. A reworded prompt changes its golden file in the same commit that raises its version and adds its pin row; never a file without a version bump (B3): a new wording is a new prompt version and its own evaluation run (P2).
"""

import hashlib
import pathlib

import pytest
from utils.prompt_literals import PromptLiterals
from utils.rendered_prompts import RenderedPrompts

from app.prompt.prompt import Prompt
from app.schemas.eval.score_history import PROMPT_SETTING

GOLDEN = pathlib.Path(__file__).parent / "golden_prompts"

# `(name, version)` -> sha256 of the template. Rows are only added, never edited: rewording a prompt means a new version and a new row, and a
# row that is changed to fit new wording defeats the test (B3). A change to the code that assembles a prompt (`render`, `listing`, a label) changes
# a file in `golden_prompts/`; it needs the version of the prompt it feeds raised, in `app/prompt/`, in the same change.
TEMPLATE_PINS = {
    # From the strings on `main` before RAG-7.5 (hashed before any was moved):
    (
        "chat-answer-rules",
        1,
    ): "e7b83051205ef53fa3f4bf2d9f4833a02f91a30235f0a11452398796b9886986",
    (
        "chunk-grader",
        1,
    ): "c4797d4ffd817e241f5d59cb00fcf9ef62088c5f59ed8794e8e960991c5afb51",
    (
        "context-write",
        1,
    ): "f670255b62460fa8ae85bdbdb1231bb808471e9d2029c9ce7014469b0d59863c",
    (
        "draft-answerable",
        1,
    ): "76723407e166fc3e111e085e9ad97fceaebbaa60c70f2aa28c70d004e3eed8ff",
    (
        "draft-unanswerable",
        1,
    ): "c792cdf2b810cf113da18e6fcf8f29c3521589f23cd7dffeb25f1913a01d9424",
    (
        "entity-extract",
        1,
    ): "67a30bae14c349240037974f96c86a4e7101a55cea2dd6cfca148b2346fa7201",
    (
        "hyde-passage",
        1,
    ): "b5408001198f023e9b457eb572112ec8583fa3e7b2170b2e40663023d418fa5d",
    (
        "memory-extract-instructions",
        1,
    ): "0a03c41eaddb8e396a6d647c40cf1c7914ae365178dc7738e9c8eab99c481e4e",
    (
        "memory-extract-memories",
        1,
    ): "fc9f4f8a251168125e9f698520e086a7118fda02b130b8d34118e756907a7758",
    (
        "memory-extract-message",
        1,
    ): "8d3387f4fccc7a50e1f0777e3386724af986ff3ca1c46ce63ad75eec4f2b84b7",
    (
        "multi-query",
        1,
    ): "6480ddbda5cfc3de33fd8d3f891843e4fdd06c4853d2779ffc9b4c8cda17cd53",
    (
        "query-reformulator",
        1,
    ): "923a296a1cc4b242f6bfb2b1d95491e259cd33ad83f56c6f45f0f0cec11a22d5",
    (
        "query-rewrite",
        1,
    ): "6ae0075cba14d86ea7a1cad537beb06260920b7d3e73f905996ca14615b3175a",
    (
        "query-rewrite-summary",
        1,
    ): "83a46b20e5178c0f11a1f35139b10debd5323c40b0e5ca067f3162412fc1750c",
    (
        "question-entities",
        1,
    ): "1838b2e299bdeb723fcb4ee8e0107917af2617ffb0901f2ef0ebf53749c1625f",
    (
        "rewrite-memory-rule",
        1,
    ): "2e29702c27f73e92fa87b1844585f55a36f54b30a82895fa44281aecc52e509b",
    (
        "self-query-section",
        1,
    ): "6e098b77d52db2b6376ac847f7a05091b1b702601fe650031cffa5bf20b7d3ac",
    (
        "summary-instructions",
        1,
    ): "edc3d4606c0bbbc23bcb48883005d942cc73620be3740e3765543d1f9bcf518c",
    # Added by RAG-7.5: wording that was a literal inside the code that assembles a prompt, or a part of one (its rendered text is pinned by `golden_prompts/`).
    (
        "chat-answer-chunk",
        1,
    ): "df5ae83babb3c849ee76839d03db211cfef751046981524d5b455c0b722c5e6a",
    (
        "chat-answer-context",
        1,
    ): "d0e2a959d6b105545d4fa8a4443eb3af520471e435f9365a164e17e65ea0390e",
    (
        "conversation-turn",
        1,
    ): "14ddce69d3f323c7e1aae863b893c8c871f9caf5c3df2d3ec1959defb40253c8",
    (
        "draft-reason-case-schema",
        1,
    ): "2cdb535478d7ec6fe5e578306e88de8b03a15445887c7317a18a3b5db7ab08f0",
    (
        "draft-reason-copied-passage",
        1,
    ): "765529d93cd8031fc24d869f681ae90d74722bbdf072f4178eee075b66aa09b9",
    (
        "draft-reason-empty",
        1,
    ): "e7431e6ffb50aeac03706ec3570fcb988846d6a65e4f2168edf02b8fd6357a6d",
    (
        "draft-reason-mentions-passage",
        1,
    ): "b6ca2086897ca65690268d78f158289d4200bc51171ce97d0385b6e54737c392",
    (
        "draft-reason-schema-reply",
        1,
    ): "e8991058e1ac8e78d141d9b004c1faf4270aa5210138aa312b1715405bed5c07",
    (
        "draft-retry",
        1,
    ): "962b36d13b2cb5aa22f398b60339c114b34f4cd3c8696ee63902b1ddc794286f",
    (
        "memory-none",
        1,
    ): "552e423045fcbd949252397b4bee754f0b8f99b1bbbe41edc9b25dbfc81b146a",
    (
        "rewrite-conversation-block",
        1,
    ): "484dfbb9dd855c471ebadaac7236f8909960f24084154e8c8195577a06e3cdbc",
    (
        "rewrite-followup-label",
        1,
    ): "1650c6ec206b330cc89ac226b8c0eb4e78af94b251d4f14cd8227bd840205441",
    (
        "rewrite-memories-block",
        1,
    ): "62b0f80f3e1d1263f2b4db097b0d867dc72203d848a8ebf9557b3476d731e573",
    (
        "rewrite-question-label",
        1,
    ): "b6f9739c2a651441320a36e444c6c6555e988db27bf7bce3cdf57bbd5a44e4f3",
    (
        "rewrite-summary-block",
        1,
    ): "5f9c1c79c14fe3ccf1eabc8a9885accaf374e06cb9841726c6512e9c2a5b52ed",
    (
        "summary-none",
        1,
    ): "6a02603d4436f06f2491733b3608a374498e20e4f79d4a581c7345584c491aac",
    (
        "summary-turns",
        1,
    ): "ab2437704df945f0c1f0c910dac3f06b586e8cc3f5b47b3bfdef0c30c0f33553",
}


@pytest.mark.parametrize("case", RenderedPrompts.CASES)
async def test_a_prompt_is_the_text_it_was_before_the_move(case: str) -> None:
    golden = (GOLDEN / f"{case}.txt").read_text(encoding="utf-8")

    assert await RenderedPrompts.render(case) == golden


def test_every_golden_file_has_a_case_and_every_case_a_file() -> None:
    files = {path.stem for path in GOLDEN.glob("*.txt")}

    assert files == set(RenderedPrompts.CASES)


@pytest.mark.parametrize(
    "prompt", PromptLiterals.prompts(), ids=lambda prompt: prompt.name
)
def test_a_template_is_the_wording_pinned_for_its_version(prompt: Prompt) -> None:
    pinned = TEMPLATE_PINS.get((prompt.name, prompt.version))

    assert pinned is not None, (
        f"{prompt.name} version {prompt.version} has no row in TEMPLATE_PINS: a new version needs one"
    )
    assert hashlib.sha256(prompt.template.encode()).hexdigest() == pinned, (
        f"{prompt.name} was reworded without a new version"
    )


def test_the_names_of_the_prompts_are_unique() -> None:
    names = [prompt.name for prompt in PromptLiterals.prompts()]

    assert len(names) == len(set(names))


def test_every_prompt_name_has_a_pinned_row() -> None:
    names = {prompt.name for prompt in PromptLiterals.prompts()}

    assert names == {name for name, _version in TEMPLATE_PINS}


def test_no_wording_outside_app_prompt() -> None:
    assert PromptLiterals.leftovers() == []


@pytest.mark.parametrize(
    "source",
    [
        'turn = f"User: {question}\\nAssistant: {answer}"',
        'label = "(none)"',
    ],
    ids=["the conversation f-string", "a placeholder"],
)
def test_wording_left_in_a_module_is_found(source: str, tmp_path: pathlib.Path) -> None:
    # The check must fail on the shapes it exists for, which the clean tree above cannot show.
    (tmp_path / "service.py").write_text(source, encoding="utf-8")

    assert PromptLiterals.leftovers(tmp_path) != []


def test_a_long_sentence_of_a_prompt_left_in_a_module_is_found(
    tmp_path: pathlib.Path,
) -> None:
    (prompt,) = (p for p in PromptLiterals.prompts() if p.name == "chunk-grader")
    sentence = max(PromptLiterals.segments(prompt), key=len)
    (tmp_path / "service.py").write_text(f"text = {sentence!r}", encoding="utf-8")

    assert PromptLiterals.leftovers(tmp_path) != []


# The prompts a full run never reaches, so `RunSettings.prompts` does not record them (ADR-154): the rewrite and the summary only run with
# a chat history, the memory extractor in its own service, the drafter and the entity and context writers outside a scored run
# (`context_prompt` and `graph_prompt` record the last two).
NOT_RECORDED = {
    "context-write",
    "conversation-turn",
    "draft-answerable",
    "draft-reason-case-schema",
    "draft-reason-copied-passage",
    "draft-reason-empty",
    "draft-reason-mentions-passage",
    "draft-reason-schema-reply",
    "draft-retry",
    "draft-unanswerable",
    "entity-extract",
    "memory-extract-instructions",
    "memory-extract-memories",
    "memory-extract-message",
    "memory-none",
    "query-rewrite",
    "query-rewrite-summary",
    "rewrite-conversation-block",
    "rewrite-followup-label",
    "rewrite-memories-block",
    "rewrite-memory-rule",
    "rewrite-question-label",
    "rewrite-summary-block",
    "summary-instructions",
    "summary-none",
    "summary-turns",
}


def test_every_prompt_is_recorded_by_a_run_or_listed_as_not_recorded() -> None:
    # A prompt in neither place would be reworded without `scores.json` saying so (P2).
    names = {prompt.name for prompt in PromptLiterals.prompts()}

    assert names - set(PROMPT_SETTING) == NOT_RECORDED
    assert set(PROMPT_SETTING) <= names
