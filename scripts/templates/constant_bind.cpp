{% if constant.unimplemented %}
{% include 'unimpl_constant_bind.cpp' ignore missing %}
{% else %}
{% import 'util.cpp' as util_macro %}
{%- call util_macro.ifdef(constant.flags) %}
    defineBindingConstant(state, targetObject,
        {{ name ~ 'Function' if not constant.unforgeable and not primary_global else 'nullptr' }},
        "{{ constant.name }}", ValueRef::create({{ constant.value }}));
{%- endcall %}
{% endif %}
