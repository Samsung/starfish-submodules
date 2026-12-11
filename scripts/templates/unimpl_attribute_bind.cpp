{% import 'util.cpp' as util_macro %}
{% if strict_mode %}
{%- call util_macro.ifdef(attribute.flags) %}
    defineBindingAttribute(state, targetObject, "{{ attribute.name }}",
        {{ attribute.name }}UnimplementedFunction,
        {{ attribute.name }}UnimplementedFunction, false);
{% endcall %}
{% endif %}
