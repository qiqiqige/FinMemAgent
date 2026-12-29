from backend.app.tools.builtin import build_default_registry


def test_registry_calculator_is_typed_and_safe():
    registry = build_default_registry()
    result = registry.invoke('calculate', {'expression': '(revenue - cost) / revenue', 'variables': {'revenue': 100, 'cost': 40}})
    assert result['value'] == 0.6


def test_registry_rejects_unknown_tool():
    registry = build_default_registry()
    try:
        registry.invoke('shell', {})
    except KeyError:
        return
    raise AssertionError('unknown tool should be rejected')
