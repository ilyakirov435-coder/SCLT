COMPILE_PROMPTS = [
    (
        "Fill in the C++17 skeleton according to the markers:\n\n"
        "1. Implement only `// [AI_TASK: ...]` markers. Do not change function signatures, templates, structs, `#include` directives, or existing code outside `[AI_TASK]`.\n"
        "2. In `void` functions (AF), implement the actions described in `[AI_TASK]` steps. In `bool` functions (AC), implement the condition check and replace `return false;` with the actual result.\n"
        "3. Replace `bool <flag> = false;` stubs under `контекстный флаг` comments with real state checks.\n"
        "4. Follow `[MEMORY_RULE]`: for `take` parameters, you must call `delete` / `delete[]` and set the pointer to `nullptr`; for all other parameters, calling `delete` is forbidden.\n"
        "5. Using `new`, `malloc`, `calloc`, `realloc`, `free`, and `goto` is forbidden.\n"
        "6. Output only the complete C++17 code without explanations or markdown blocks."
    ),
    (
        "Заполни каркас на C++17 по разметке:\n\n"
        "1. Реализуй только маркеры `// [AI_TASK: ...]`. Не меняй сигнатуры функций, шаблоны, структуры, `#include` и существующий код вне `[AI_TASK]`.\n"
        "2. В `void`-функциях (AF) реализуй действия по шагам `[AI_TASK]`. В `bool`-функциях (AC) реализуй проверку и замени `return false;` на результат.\n"
        "3. Замени заглушки `bool <flag> = false;` под комментариями `контекстный флаг` на реальную проверку.\n"
        "4. Соблюдай `[MEMORY_RULE]`: для параметров с `take` обязательно вызови `delete` / `delete[]` и обнули указатель; для остальных параметров вызов `delete` запрещён.\n"
        "5. Запрещено использовать `new`, `malloc`, `calloc`, `realloc`, `free` и `goto`.\n"
        "6. Выведи только готовый код C++17 без пояснений и без markdown-блоков."
    ),
]

DECOMPILE_PROMPTS = [
    (
        "Convert the C++17 code into an SCLT DSL skeleton:\n\n"
        "1. Use SCLT syntax: `def`, `CREATE AF` / `CREATE AC`, `CALL AF` / `CALL AC`, `arg(\"description\", var)`, `ALLOC`, `FREE`, `take`, `Vec2{...}`, `Vec3{...}`, `print(...)`, `input(...)`, `if`/`else`, `while`, `for i in range(...)`.\n"
        "2. Move complex low-level logic inside `CREATE AF` and `CREATE AC` into `\"key\" = arg(\"description\", var);` steps.\n"
        "3. Replace raw `new` / `delete` with `ALLOC` / `FREE` and preserve pointer ownership via `take`.\n"
        "4. Do not use `ALLOW`, `DENY`, or `@ENV` directives.\n"
        "5. Output only valid SCLT code without explanations or markdown blocks."
    ),
    (
        "Преобразуй код на C++17 в скелет на языке SCLT:\n\n"
        "1. Используй синтаксис SCLT: `def`, `CREATE AF` / `CREATE AC`, `CALL AF` / `CALL AC`, `arg(\"описание\", var)`, `ALLOC`, `FREE`, `take`, `Vec2{...}`, `Vec3{...}`, `print(...)`, `input(...)`, `if`/`else`, `while`, `for i in range(...)`.\n"
        "2. Сложные низкоуровневые шаги внутри `CREATE AF` и `CREATE AC` вынеси в инструкции `\"ключ\" = arg(\"описание\", var);`.\n"
        "3. Замени `new` и `delete` на `ALLOC` и `FREE`, сохраняя передачу владения через `take`.\n"
        "4. Не используй директивы `ALLOW`, `DENY` и `@ENV`.\n"
        "5. Выведи только валидный код SCLT без пояснений и без markdown-блоков."
    ),
]
