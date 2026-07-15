import pytest

from app.llm.base import LLMOutputError, extract_json, extract_json_list


def test_plain_json():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json_list("[1, 2]") == [1, 2]


def test_fenced_json():
    text = 'Here you go:\n```json\n[{"title": "t"}]\n```\nDone.'
    assert extract_json_list(text) == [{"title": "t"}]


def test_json_embedded_in_prose():
    text = 'Sure! The tasks are: [{"title": "a"}, {"title": "b"}] — let me know.'
    assert extract_json_list(text) == [{"title": "a"}, {"title": "b"}]


def test_wrapped_list_is_unwrapped():
    assert extract_json_list('{"tasks": [{"title": "x"}]}') == [{"title": "x"}]


def test_brackets_inside_strings_do_not_confuse_parser():
    text = 'prefix {"summary": "uses arr[0] and {braces}", "files": []} suffix'
    assert extract_json(text) == {"summary": "uses arr[0] and {braces}", "files": []}


def test_garbage_raises():
    with pytest.raises(LLMOutputError):
        extract_json("no json here at all")
