{% import 'util.cpp' as util_macro %}
{% if attribute.unimplemented %}
{% include 'unimpl_attribute_bind.cpp' ignore missing %}
{% else %}
{%- call util_macro.ifdef(attribute.flags) %}
{% if attribute.exposed == ["Window"] %}
    if (fetchScriptBindingInstance(state->context())->hasWindow()) {
{% endif %}
    defineBindingAttribute(state, {{ name ~ "Function" if attribute.static else "targetObject" }}, "{{ attribute.name }}",
        {{ util_macro.gen_getter_function(attribute, name) }},
        {{ util_macro.gen_setter_function(attribute, name) if attribute.setter else 'nullptr' }},
        {{ 'false' if attribute.unforgeable else 'true' }});
{% if attribute.exposed == ["Window"] %}
    }
{% endif %}
{% endcall %}
{% endif %}
