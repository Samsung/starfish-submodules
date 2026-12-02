{% import 'util.cpp' as util_macro %}
{% if function.custom %}
{% call util_macro.ifdef(function.flags) %}
extern ValueRef* {{ function.name }}{{ name }}Function(ExecutionStateRef* state, ValueRef* thisValue, size_t argc, ValueRef** argv, bool isNewExpression);
{% endcall %}
{% else %}
{%- macro gen_check_arg(type, aname) -%}
    {% if type.nullable %}
({{ aname }}->isUndefinedOrNull() || {{ util_macro.gen_check_type(type, aname)|trim }})
    {%- else %}
{{ util_macro.gen_check_type(type, aname)|trim }}
    {%- endif %}
{%- endmacro -%}
{%- macro gen_count_and(fn) -%}
{{ '%s && '|format(fn.arg_count_condition) if fn.arg_count_condition }}
{%- endmacro -%}
{% set skip_type_check = True %}
{% for fn in function.operations %}
{% if fn.conditions|length > 0 %}
{% call util_macro.ifdef(fn.flags) %}
// Strong type checker (Check types for all arguments if possible)
static bool {{ '%s%s'|format(fn.name, fn.id) }}Checker(ExecutionStateRef* state, ValueRef* thisValue, size_t argc, ValueRef** argv, bool isNewExpression)
{
    {% for argidx in fn.conditions %}
    ValueRef* arg{{argidx}} = argv[{{argidx}}];
    if (!{{ gen_check_arg(fn.arguments[argidx].type, 'arg%d'|format(argidx)) }}) {
        return false;
    }
    {% endfor %}
    return true;
}
{% if fn.strong_condition_count > 0 and fn.strong_condition_count != fn.conditions|length %}
// Weak type checker (Check types for only strong types)
static bool {{ '%s%sWeak'|format(fn.name, fn.id) }}Checker(ExecutionStateRef* state, ValueRef* thisValue, size_t argc, ValueRef** argv, bool isNewExpression)
{
    {% for argidx in fn.conditions %}
        {% if fn.arguments[argidx].type.kind in strong_type_kinds %}
    ValueRef* arg{{argidx}} = argv[{{argidx}}];
    if (!{{ gen_check_arg(fn.arguments[argidx].type, 'arg%d'|format(argidx)) }}) {
        return false;
    }
        {% endif %}
    {% endfor %}
    return true;
}
{% endif %}
{% endcall %}
{% endif %}
{% set function = fn %}
{% include 'function_impl.cpp' ignore missing %}
{% endfor %}
{# Overloads all return a promise or none do (WebIDL 2.5.8); wrapping the
   dispatcher rejects for every overload, see function_impl.cpp. #}
{% set rejects = function.operations[0].return.kind == 'Promise' %}
static ValueRef* {{ function.name }}Function{{ 'Steps' if rejects }}(ExecutionStateRef* state, ValueRef* thisValue, size_t argc, ValueRef** argv, bool isNewExpression)
{
    {% if function.max_arg_count is not none %}
    size_t argCount = argc < {{ function.max_arg_count }} ? argc : {{ function.max_arg_count }};
    {% else %}
    size_t argCount = argc;
    {% endif %}
    {% set hasCondition = [] %}
    // NOTE Some of conditions below never be reached
    {% for fn in function.operations %}
        {% set cond = 'false' %}
        {% if fn.conditions|length > 0 %}
            {% set sigfn = '%s%sChecker(state, thisValue, argc, argv, isNewExpression)'|format(fn.name, fn.id) %}
{% call util_macro.ifdef(fn.flags) %}
    if ({{ gen_count_and(fn) }}{{sigfn}}) {
        {{ 'return %s%sFunction(state, thisValue, argc, argv, isNewExpression);'|format(fn.name, fn.id) }}
    }
{% endcall %}
        {% else %}
            {% set cond = 'true' %}
        {% endif %}
        {% set hasCondition = hasCondition.append(cond) %}
    {% endfor %}
    {% set hasStrongCondition = [] %}
    {% for fn in function.operations %}
        {% set cond = 'false' %}
        {% if fn.conditions|length > 0 and fn.strong_condition_count != fn.conditions|length %}
            {% if fn.strong_condition_count > 0 %}
                {% set sigfn = '%s%sWeakChecker(state, thisValue, argc, argv, isNewExpression)'|format(fn.name, fn.id) %}
{% call util_macro.ifdef(fn.flags) %}
    if ({{ gen_count_and(fn) }}{{sigfn}}) {
        {{ 'return %s%sFunction(state, thisValue, argc, argv, isNewExpression);'|format(fn.name, fn.id) }}
    }
{% endcall %}
            {% else %}
                {% set cond = 'true' %}
            {% endif %}
        {% endif %}
        {% set hasStrongCondition = hasStrongCondition.append(cond) %}
    {% endfor %}
    {% set generate_exception = namespace(flag=true) %}
    {% for fn in function.operations %}
        {% if hasCondition[loop.index-1] == 'true' or hasStrongCondition[loop.index-1] == 'true' %}
{% call util_macro.ifdef(fn.flags) %}
    {% if fn.arg_count_condition %}
    if ({{ fn.arg_count_condition }}) {
        {{ 'return %s%sFunction(state, thisValue, argc, argv, isNewExpression);'|format(fn.name, fn.id) }}
    }
    {% else %}
        {% set generate_exception.flag = false %}
    {{ 'return %s%sFunction(state, thisValue, argc, argv, isNewExpression);'|format(fn.name, fn.id) }}
    {% endif %}
{% endcall %}
        {% endif %}
    {% endfor %}
    {% if generate_exception.flag == true %}
    COMPOSE_MESSAGE(msg, FAILED_TO_EXECUTE, "{{ function.name }}", "{{ name }}", SIGNATURE_NOT_FOUND);
    THROW_EXCEPTION(msg);
    {% endif %}
}
{% if rejects %}

static ValueRef* {{ function.name }}Function(ExecutionStateRef* state, ValueRef* thisValue, size_t argc, ValueRef** argv, bool isNewExpression)
{
    return callPromiseOperation(state, thisValue, argc, argv, isNewExpression, {{ function.name }}FunctionSteps);
}
{% endif %}

{% endif %}
