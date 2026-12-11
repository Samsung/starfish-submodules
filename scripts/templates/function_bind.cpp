{%- if not function.name == '_unnamed_' and (not function.unimplemented or strict_mode) %}
{% import 'util.cpp' as util_macro %}
{% call util_macro.ifdef(function.flags) %}
    {% set fn_name = '%s%s'|format(function.name, name)
                      if function.custom else function.name %}
    {% set fn_static = function.static if not function.operations else function.operations[0].static %}
    defineBindingOperation(state, context, {{ name ~ 'Function' if fn_static else 'targetObject' }},
        "{{ function.name }}", {{ fn_name }}Function, {{ function.min_passed_count|default(0) }},
        {{ 'false' if function.force_deny_strict else 'true' }},
        {{ 'true' if function.unforgeable else 'false' }});
{% endcall %}
{% endif %}
