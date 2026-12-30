from __future__ import annotations

from typing import Any, Dict, Optional

MESSAGES: Dict[str, Dict[str, str]] = {
    "ru": {
        "alloc_exists": "Строка {line}: Переменная '{name}' уже выделена (утечка памяти при перезаписи).",
        "uaf": "Строка {line}: Обращение к уже освобождённой памяти или закрытому файлу '{name}' (Use-After-Free).",
        "uam": "Строка {line}: Обращение к ресурсу '{name}', права на который уже переданы в '{moved_to}' (Use-After-Move).",
        "move_unalloc": "Строка {line}: Передача владения '{name}' в '{target_fn}', но ресурс '{name}' не был выделен через alloc.",
        "move_freed": "Строка {line}: Попытка передать уже освобождённый ресурс '{name}' в '{target_fn}'.",
        "move_again": "Строка {line}: Повторная передача владения '{name}' в '{target_fn}' (ранее передана в '{moved_to}').",
        "free_unalloc": "Строка {line}: Попытка освободить невыделенную переменную '{name}' (нет парного alloc).",
        "double_free": "Строка {line}: Повторное освобождение ресурса '{name}' (Double-Free).",
        "free_moved": "Строка {line}: Нельзя вызвать free для '{name}' — права владения уже переданы в '{moved_to}'.",
        "leak_item": "'{k}' (выделен на строке {line})",
        "leak_end": "Утечка ресурсов в конце {scope_label}! Не освобождены: {leaks}.",
        "loop_leak": "Строка {line}: Утечка ресурсов в цикле — '{key}' выделяется на каждой итерации без free внутри цикла.",
        "loop_state": "Строка {line}: Небезопасное изменение состояния внешнего ресурса '{key}' внутри цикла ({before} -> {after} приведёт к Double-Free или Use-After-Free на следующей итерации).",
        "branch_missing": "Строка {line}: Расхождение ресурсов в ветках if/elif/else — '{key}' выделен только в части веток.",
        "branch_state": "Строка {line}: Расхождение состояний ресурса в ветках if/elif/else для '{key}' (ветка 1: {if_st}, ветка 2: {else_st}).",
        "gen_not_found": "Не найден генератор в пакете 'langs.{pkg}': {err}",
        "gen_no_class": "Пакет 'langs.{pkg}' не содержит генератор кода.",
        "bad_import": "Некорректный синтаксис import на строке {line}: {text}",
        "bad_from_import": "Некорректный синтаксис from ... import на строке {line}: {text}",
        "from_symbol_not_found": "Строка {line}: Символ '{symbol}' не найден в модуле '{module}'.",
        "scope_module": "модуля '{name}'",
        "scope_func": "функции '{name}'",
        "scope_trigger": "триггера '{name}'",
        "scope_main": "главного блока main()",
        "bad_param": "Некорректный параметр '{p}' на строке {line}",
        "bad_abstract": "Строка {line}: Некорректное объявление шаблона 'abstract': {header}",
        "bad_trigger": "Строка {line}: Некорректное объявление триггера 'trigger': {header}",
        "bad_func": "Строка {line}: Некорректное объявление функции 'func': {header}",
        "nested_abstract": "Строка {line}: Вложенные объявления 'abstract' не поддерживаются.",
        "nested_trigger": "Строка {line}: Вложенные объявления 'trigger' не поддерживаются.",
        "nested_func": "Строка {line}: Вложенные объявления 'func' не поддерживаются.",
        "decorator_outside_func": "Строка {line}: Декоратор '@...' можно использовать только внутри 'func'.",
        "trigger_not_found": "Строка {line}: Неизвестный триггер или блок '{name}' (сначала объявите 'trigger {name}(...):').",
        "abstract_not_found": "Строка {line}: Абстрактный шаблон '{name}' не объявлен.",
        "abstract_args_mismatch": "Строка {line}: Шаблон '{name}' ожидает {expected} аргументов, передано {got}.",
        "return_only_func": "Строка {line}: Оператор 'return' допустим только внутри 'func' или 'trigger'.",
        "vec2_args": "Строка {line}: Vec2 требует ровно 2 аргумента (получено {count}).",
        "vec3_args": "Строка {line}: Vec3 требует 2 или 3 аргумента (получено {count}).",
        "file_args": "Строка {line}: file() принимает 1 или 2 аргумента (путь и режим 'r'/'w'/'a'), получено {count}.",
        "bad_alloc": "Некорректный синтаксис alloc на строке {line}: ожидается выражение, Type(args), file(...) или Type[size]",
        "range_args": "Строка {line}: range() принимает от 1 до 3 аргументов (получено {count}).",
        "undeclared_aug": "Строка {line}: Переменная '{name}' не объявлена до операции '{op}'.",
        "unknown_stmt": "Неизвестная конструкция на строке {line}: {text}",
        "break_outside_loop": "Строка {line}: Оператор 'break' допустим только внутри цикла for или while.",
        "continue_outside_loop": "Строка {line}: Оператор 'continue' допустим только внутри цикла for или while.",
        "elif_without_if": "Строка {line}: Ветка 'elif' без предшествующего 'if'.",
        "const_reassign": "Строка {line}: Нельзя изменить или освободить константу '{name}'.",
        "free_const": "Строка {line}: Нельзя вызвать free для константы '{name}'.",
        "free_stack": "Строка {line}: Нельзя вызвать free или передать в take стековый массив '{name}' (освобождается автоматически).",
        "bad_stack": "Строка {line}: Некорректный синтаксис stack (ожидается: stack имя[размер] = значение;).",
        "stack_size_invalid": "Строка {line}: Размер стекового массива '{name}' должен быть целым числом больше 0.",
        "stack_init_mismatch": "Строка {line}: Для стекового массива '{name}' передано {got} элементов, но указан размер {size}.",
        "empty_list_literal": "Строка {line}: Пустой литерал списка [] не поддерживается без явного типа.",
        "cli_usage": "Использование: python parser.py <input.cpp> [output.cpp] [gen_module] [lang]",
        "cli_done": "Сгенерировано: {out_path}",
        "decomp_usage": "Использование: python decompiler.py <input.cpp> [output.cpp]",
        "decomp_done": "Декомпилировано: {out_path}",
        "decomp_not_cpp": "Ошибка: передан исходный код SCLT вместо скомпилированного C++.",
        "gen_ctx_flag": "{indent}// [AI_TASK: контекстный флаг '{flag}' - свяжи с состоянием]",
        "gen_mem_take": "    // [MEMORY_RULE: ПРАВО ВЛАДЕНИЯ (take) передано для: {params} - ОБЯЗАТЕЛЬНО освободи через delete / delete[] / close!]",
        "gen_mem_borrow": "    // [MEMORY_RULE: ТОЛЬКО ЧТЕНИЕ/ИСПОЛЬЗОВАНИЕ для: {params} - ЗАПРЕЩЕНО вызывать delete/free!]",
        "gen_free_abstract": "{indent}// [SCLT: сущность {kind} '{name}' освобождена]",

        # --- Симулятор DSL ---
        "sim_undef_func": "Строка {line}: Функция '{name}' не определена.",
        "sim_recursion_limit": "Строка {line}: Превышен предел рекурсии ({limit}).",
        "sim_args_mismatch": "Строка {line}: Функция '{name}' ожидает {expected} аргументов, передано {got}.",
        "sim_loop_limit": "Строка {line}: Превышен лимит итераций ({limit}).",
        "sim_not_iterable": "Строка {line}: Значение не итерируемо.",
        "sim_attr_err": "Строка {line}: У объекта типа {name} нет атрибута '{attr}'.",
        "sim_not_indexable": "Строка {line}: '{name}' не поддерживает индексацию.",
        "sim_type_err": "Строка {line}: Ошибка типа: {detail}.",
        "sim_index_err": "Строка {line}: Индекс {index} вне диапазона (размер {size}).",
        "sim_div_zero": "Строка {line}: Деление на ноль.",
        "sim_undef_var": "Строка {line}: Переменная '{name}' не определена.",
        "sim_bad_condition_input": "Строка {line}: Некорректный ответ '{val}' на условие: {cond}.",
    },
    "eng": {
        "alloc_exists": "Line {line}: Variable '{name}' is already allocated (memory/resource leak on overwrite).",
        "uaf": "Line {line}: Access to already freed memory or closed file '{name}' (Use-After-Free).",
        "uam": "Line {line}: Access to resource '{name}' whose ownership was already moved to '{moved_to}' (Use-After-Move).",
        "move_unalloc": "Line {line}: Moving ownership of '{name}' to '{target_fn}', but '{name}' was not allocated via alloc.",
        "move_freed": "Line {line}: Attempt to move already freed resource '{name}' to '{target_fn}'.",
        "move_again": "Line {line}: Duplicate ownership move of '{name}' to '{target_fn}' (previously moved to '{moved_to}').",
        "free_unalloc": "Line {line}: Attempt to free unallocated variable '{name}' (no matching alloc).",
        "double_free": "Line {line}: Double free of resource '{name}' (Double-Free).",
        "free_moved": "Line {line}: Cannot call free on '{name}' — ownership was already moved to '{moved_to}'.",
        "leak_item": "'{k}' (allocated at line {line})",
        "leak_end": "Resource leak at the end of {scope_label}! Unfreed resources: {leaks}.",
        "loop_leak": "Line {line}: Resource leak in loop — '{key}' is allocated on every iteration without free inside the loop.",
        "loop_state": "Line {line}: Unsafe state change of outer resource '{key}' inside loop ({before} -> {after} will cause Double-Free or Use-After-Free on the next iteration).",
        "branch_missing": "Line {line}: Resource mismatch in if/elif/else branches — '{key}' is allocated in only some branches.",
        "branch_state": "Line {line}: Resource state mismatch in if/elif/else branches for '{key}' (branch 1: {if_st}, branch 2: {else_st}).",
        "gen_not_found": "Generator not found in package 'langs.{pkg}': {err}",
        "gen_no_class": "Package 'langs.{pkg}' does not contain a code generator.",
        "bad_import": "Invalid import syntax at line {line}: {text}",
        "bad_from_import": "Invalid from ... import syntax at line {line}: {text}",
        "from_symbol_not_found": "Line {line}: Symbol '{symbol}' not found in module '{module}'.",
        "scope_module": "module '{name}'",
        "scope_func": "function '{name}'",
        "scope_trigger": "trigger '{name}'",
        "scope_main": "main() block",
        "bad_param": "Invalid parameter '{p}' at line {line}",
        "bad_abstract": "Line {line}: Invalid 'abstract' declaration: {header}",
        "bad_trigger": "Line {line}: Invalid 'trigger' declaration: {header}",
        "bad_func": "Line {line}: Invalid 'func' declaration: {header}",
        "nested_abstract": "Line {line}: Nested 'abstract' declarations are not supported.",
        "nested_trigger": "Line {line}: Nested 'trigger' declarations are not supported.",
        "nested_func": "Line {line}: Nested 'func' declarations are not supported.",
        "decorator_outside_func": "Line {line}: Decorator '@...' can only be used inside 'func'.",
        "trigger_not_found": "Line {line}: Unknown trigger or block '{name}' (declare 'trigger {name}(...):' first).",
        "abstract_not_found": "Line {line}: Abstract template '{name}' is not declared.",
        "abstract_args_mismatch": "Line {line}: Abstract '{name}' expects {expected} arguments, got {got}.",
        "return_only_func": "Line {line}: 'return' statement is only allowed inside 'func' or 'trigger'.",
        "vec2_args": "Line {line}: Vec2 requires exactly 2 arguments (got {count}).",
        "vec3_args": "Line {line}: Vec3 requires 2 or 3 arguments (got {count}).",
        "file_args": "Line {line}: file() accepts 1 or 2 arguments (path and mode 'r'/'w'/'a'), got {count}.",
        "bad_alloc": "Invalid alloc syntax at line {line}: expected expression, Type(args), file(...) or Type[size]",
        "range_args": "Line {line}: range() accepts 1 to 3 arguments (got {count}).",
        "undeclared_aug": "Line {line}: Variable '{name}' is not declared before '{op}' operation.",
        "unknown_stmt": "Unknown construct at line {line}: {text}",
        "break_outside_loop": "Line {line}: 'break' statement is only allowed inside a for or while loop.",
        "continue_outside_loop": "Line {line}: 'continue' statement is only allowed inside a for or while loop.",
        "elif_without_if": "Line {line}: 'elif' branch without preceding 'if'.",
        "const_reassign": "Line {line}: Cannot modify or free constant '{name}'.",
        "free_const": "Line {line}: Cannot call free on constant '{name}'.",
        "free_stack": "Line {line}: Cannot call free or pass stack array '{name}' to take (automatically managed).",
        "bad_stack": "Line {line}: Invalid stack array syntax (expected: stack name[size] = value;).",
        "stack_size_invalid": "Line {line}: Stack array '{name}' size must be an integer greater than 0.",
        "stack_init_mismatch": "Line {line}: Stack array '{name}' received {got} initializers, but size is {size}.",
        "empty_list_literal": "Line {line}: Empty list literal [] is not supported without an explicit type.",
        "cli_usage": "Usage: python parser.py <input.cpp> [output.cpp] [gen_module] [lang]",
        "cli_done": "Generated: {out_path}",
        "decomp_usage": "Usage: python decompiler.py <input.cpp> [output.cpp]",
        "decomp_done": "Decompiled: {out_path}",
        "decomp_not_cpp": "Error: SCLT source code provided instead of compiled C++.",
        "gen_ctx_flag": "{indent}// [AI_TASK: context flag '{flag}' - bind to state]",
        "gen_mem_take": "    // [MEMORY_RULE: OWNERSHIP (take) transferred for: {params} - MUST be freed via delete / delete[] / close!]",
        "gen_mem_borrow": "    // [MEMORY_RULE: READ-ONLY / BORROWED for: {params} - DO NOT call delete/free!]",
        "gen_free_abstract": "{indent}// [SCLT: {kind} '{name}' freed]",

        # --- DSL simulator ---
        "sim_undef_func": "Line {line}: Undefined function '{name}'.",
        "sim_recursion_limit": "Line {line}: Recursion limit exceeded ({limit}).",
        "sim_args_mismatch": "Line {line}: Function '{name}' expects {expected} arguments, got {got}.",
        "sim_loop_limit": "Line {line}: Loop iteration limit exceeded ({limit}).",
        "sim_not_iterable": "Line {line}: Value is not iterable.",
        "sim_attr_err": "Line {line}: Object of type {name} has no attribute '{attr}'.",
        "sim_not_indexable": "Line {line}: '{name}' is not indexable.",
        "sim_type_err": "Line {line}: Type error: {detail}.",
        "sim_index_err": "Line {line}: Index {index} out of range (size {size}).",
        "sim_div_zero": "Line {line}: Division by zero.",
        "sim_undef_var": "Line {line}: Variable '{name}' is undefined.",
        "sim_bad_condition_input": "Line {line}: Invalid answer '{val}' for condition: {cond}.",
    },
}


def normalize_lang(lang: Optional[str]) -> str:
    if not lang:
        return "eng"
    val = lang.strip().lower()
    if val in ("ru", "rus", "russian"):
        return "ru"
    return "eng"


def register_messages(extra: Dict[str, Dict[str, str]]) -> None:
    for lang_key, mapping in extra.items():
        norm = normalize_lang(lang_key)
        if norm not in MESSAGES:
            MESSAGES[norm] = {}
        MESSAGES[norm].update(mapping)


def get_message(lang: str, key: str, **kwargs: Any) -> str:
    norm = normalize_lang(lang)
    table = MESSAGES.get(norm, MESSAGES["eng"])
    template = table.get(key, MESSAGES["eng"].get(key, key))
    try:
        return template.format(**kwargs) if kwargs else template
    except (KeyError, IndexError):
        return template


msg = get_message