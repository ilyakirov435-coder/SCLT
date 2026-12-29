COMPILE_PROMPTS = [
    (
        "Fill in the C++17 skeleton according to the markers:\n\n"
        "1. Implement only `// [AI_TASK: ...]` and `/* [AI_EVAL: ...] */ 0` markers. Do not change function signatures, templates, structs, `#include` directives, `// [SCLT_...]` metadata comments, or existing code outside AI markers.\n"
        "2. Respect `// [AI_CONTEXT: ...]` comments as the execution condition/context for the `// [AI_TASK: ...]` steps that follow.\n"
        "3. When a `// [AI_TASK: ... -> <var>]` marker is followed by `auto <var> = 0; // AI_FILL`, replace the initializer `0` (or assign `<var>`) with the computed result of the described task.\n"
        "4. Replace `/* [AI_EVAL: ...] */ 0` expressions inside conditions with actual C++ boolean/integer checks (`1` for true, `0` for false). In `bool` trigger functions, replace `return false;` stubs with the actual condition result.\n"
        "5. Follow `[MEMORY_RULE]`: for `take` parameters, you must call `delete` / `delete[]` and set the pointer to `nullptr`; for all other parameters, calling `delete` is forbidden.\n"
        "6. Using raw `new`, `malloc`, `calloc`, `realloc`, `free`, and `goto` is forbidden."
    ),
    (
        "Заполни каркас на C++17 по разметке:\n\n"
        "1. Реализуй только маркеры `// [AI_TASK: ...]` и `/* [AI_EVAL: ...] */ 0`. Не меняй сигнатуры функций, шаблоны, структуры, `#include`, мета-комментарии `// [SCLT_...]` и существующий код вне AI-маркеров.\n"
        "2. Учитывай комментарии `// [AI_CONTEXT: ...]` как условие и контекст выполнения для следующих за ними шагов `// [AI_TASK: ...]`.\n"
        "3. Если за маркером `// [AI_TASK: ... -> <var>]` идёт строка `auto <var> = 0; // AI_FILL`, замени инициализатор `0` на вычисленный результат задачи.\n"
        "4. Замени выражения `/* [AI_EVAL: ...] */ 0` в условиях на реальные проверки C++ (`1` — истина, `0` — ложь). В `bool`-функциях триггеров замени заглушки на реальный результат проверки.\n"
        "5. Соблюдай `[MEMORY_RULE]`: для параметров с `take` обязательно вызови `delete` / `delete[]` и обнули указатель; для остальных параметров вызов `delete` запрещён.\n"
        "6. Запрещено использовать сырые `new`, `malloc`, `calloc`, `realloc`, `free` и `goto`."
    ),
]

DECOMPILE_PROMPTS = [
    (
        "Convert the C++17 code into an SCLT DSL skeleton:\n\n"
        "1. Use the modern SCLT syntax: `abstract name(params):`, `func name(params):`, `trigger name(params):`, decorators `@template(args);`, `condition(...)`, `arg(...)`, AI condition tuples `(\"question \", var) == 1`, `alloc`, `free`, `take`, `Vec2(...)`, `Vec3(...)`, `print(...)`, `input(...)`, `if`/`elif`/`else`, `while`, `for i in range(...)`.\n"
        "2. Do not use legacy keywords (`create`, `call`, `afunc`, `aclass`, `def`, `spec`).\n"
        "3. Extract reusable behavioral patterns into `abstract` templates with `condition(...)` and action blocks containing `arg(...)` steps, and inherit them in `func` via `@template(...)`.\n"
        "4. Represent event conditions as `trigger name(params):` returning `true;` when triggered, and handle them via `name(args):` blocks.\n"
        "5. Replace raw `new` / `delete` with `alloc` / `free` and preserve pointer ownership via `take`."
    ),
    (
        "Преобразуй код на C++17 в скелет на языке SCLT:\n\n"
        "1. Используй актуальный синтаксис SCLT: `abstract name(params):`, `func name(params):`, `trigger name(params):`, декораторы `@template(args);`, `condition(...)`, `arg(...)`, AI-условия в скобках `(\"вопрос \", var) == 1`, `alloc`, `free`, `take`, `Vec2(...)`, `Vec3(...)`, `print(...)`, `input(...)`, `if`/`elif`/`else`, `while`, `for i in range(...)`.\n"
        "2. Не используй устаревшие ключевые слова (`create`, `call`, `afunc`, `aclass`, `def`, `spec`).\n"
        "3. Повторяющиеся шаблоны поведения выноси в `abstract` с `condition(...)` и методами на базе `arg(...)`, а наследуй их в `func` через `@template(...)`.\n"
        "4. Событийные проверки оформляй как `trigger name(params):` с возвратом `true;` при срабатывании, а реакцию на них — через блоки `name(args):`.\n"
        "5. Замени сырые `new` и `delete` на `alloc` и `free`, сохраняя передачу владения через `take`."
    ),
]
