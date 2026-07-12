import sys
import types

playwright_module = types.ModuleType("playwright")
playwright_async_api_module = types.ModuleType("playwright.async_api")
playwright_async_api_module.async_playwright = lambda: None
playwright_async_api_module.Page = object
sys.modules.setdefault("playwright", playwright_module)
sys.modules.setdefault("playwright.async_api", playwright_async_api_module)

from app.core.executor import inherit_optional_for_child_actions


def test_inherit_optional_marks_child_actions_without_mutating_source():
    child_actions = [
        {"type": "click", "selector": "#a"},
        {"type": "fill", "selector": "#b", "optional": False},
        {"type": "wait", "condition": "timeout", "optional": True},
    ]

    inherited = inherit_optional_for_child_actions(child_actions, parent_optional=True)

    assert [action["optional"] for action in inherited] == [True, True, True]
    assert "optional" not in child_actions[0]
    assert child_actions[1]["optional"] is False
    assert child_actions[2]["optional"] is True


def test_inherit_optional_leaves_child_actions_unchanged_when_parent_is_required():
    child_actions = [
        {"type": "click", "selector": "#a"},
        {"type": "fill", "selector": "#b", "optional": False},
    ]

    inherited = inherit_optional_for_child_actions(child_actions, parent_optional=False)

    assert inherited == child_actions


def test_inherit_optional_marks_nested_child_actions():
    child_actions = [
        {
            "type": "group",
            "actions": [
                {"type": "click", "selector": "#a"},
                {"type": "if", "then": [{"type": "fill", "selector": "#b"}]},
            ],
        }
    ]

    inherited = inherit_optional_for_child_actions(child_actions, parent_optional=True)

    assert inherited[0]["optional"] is True
    assert inherited[0]["actions"][0]["optional"] is True
    assert inherited[0]["actions"][1]["optional"] is True
    assert inherited[0]["actions"][1]["then"][0]["optional"] is True
    assert "optional" not in child_actions[0]
    assert "optional" not in child_actions[0]["actions"][0]
