    {% if constructor and constructor.name|length == 0 and (not constructor.unimplemented or strict_mode) %}
    {% set callback = name|lower ~ 'Constructor' %}
    {% set length = constructor.min_passed_count|default(0) %}
    {% else %}
    {% set callback = 'errorOnConstructorFunction' %}
    {% set length = 0 %}
    {% endif %}
    auto binding = createBindingInterface(state, scriptBindingInstance, "{{ name }}",
        {{ callback }}, {{ length }}, {{ '&ScriptBindingInstance::fn' ~ parent.name if parent else 'NullOption' }},
        {{ 'true' if not parent and constructor and constructor.prototype == 'Error' else 'false' }});
    auto* {{ name }}Function = binding.constructor;
