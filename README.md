
<div align="center">
  <img src="assets/banner.png" alt="SCLT Lang">
</div>

**Declarative DSL and minimal IDE for generating memory-safe C++17 skeletons with AI task markers and post-generation verification**

<div align="center">

![SCLT Lang](assets/banner.svg)

**Declarative DSL and minimal IDE for generating memory-safe C++17 skeletons with AI task markers and post-generation verification**

[![C++17](https://img.shields.io/badge/C++-17-blue.svg)](https://en.cppreference.com/w/cpp/17)
[![Python](https://img.shields.io/badge/Python-3.10%2B-yellow.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-mit--not--claude-green.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows-lightgrey.svg)]()
[![Status](https://img.shields.io/badge/status-active-brightgreen.svg)]()


</div>

---

## Overview

**SCLT** is a declarative domain-specific language (DSL) and development environment for generating **memory-safe C++17 skeletons** intended for AI completion. The architecture is modular and extensible to other target languages and external compilers.

It lets you define architecture, abstract actions, stack/heap memory ownership rules, and file operations, while a built-in inspector verifies AI-generated code for leaks and contract compliance.

<div align="center">

| Declarative DSL | Memory-safe C++17 | AI markers | Post-verification |
|:---:|:---:|:---:|:---:|
| Strict syntax | No leaks or UAF | `// [AI_TASK: ...]` | Trust score 0–100 |

</div>

---

## SCLT Documentation

### Basic Syntax Rules

| Rule | Description |
|------|-------------|
| **Indentation** | Strictly **4 spaces** for nested blocks |
| **Line endings** | Single statements end with `;` · Block headers (`def`, `create afunc`, `create aclass`, `call`, `if`, `elif`, `else`, `while`, `for`) end with `:` |
| **Comments** | Single-line: `//` or `#` |
| **Identifiers** | Hyphens are supported (`hold-down` → `hold_down` when transpiled to C++) |

---

### 1. Variables, Constants & Types

Types are inferred automatically on first assignment:

```sclt
count = 10;                    // int
speed = 15.5;                  // double
title = "SCLT Engine";         // std::string
is_active = true;              // bool
color_hex = 0xFF00AA;          // int (hex literal)
pos2d = Vec2(0.0, -1.0);       // Vec2 {0.0, -1.0}
pos3d = Vec3(1.0, 2.0, 3.0);   // Vec3 {1.0, 2.0, 3.0}

// Compile-time constants (transpiles to constexpr auto)
const MAX_SPEED = 100.0;
const GRAVITY = 9.81;
```

> **Notes**
> - `Vec2(x, y)` and `Vec3(x, y, z)` (curly-brace `Vec2{...}` / `Vec3{...}` also supported) automatically include `struct Vec2` / `struct Vec3` definitions in the generated C++ file.
> - Struct fields can be read and mutated directly: `pos3d.x = pos3d.x + 5.5;`
> - Compound assignments are supported: `+=`, `-=`, `*=`, `/=`, `%=`
> - Reassigning a `const` variable is blocked at transpile time

---

### 2. Lists & Stack Arrays

#### Dynamic Lists (`std::vector`)

```sclt
// Standard and shorthand list initialization
items = [10, -5, 0, 25, 999, 42];
ark["hello", "test"];

// Indexing
if ark[1] == "test":
    items[0] = 100;
```

#### Fixed Stack Buffers (`std::array`)

For deterministic zero-overhead buffers on the stack without heap allocation or manual `free`:

```sclt
// 1. Zero/default-initialized stack array of 16 elements
stack buffer[16] = 0;

// 2. Explicit element list
stack coords[3] = [10.0, 20.0, 0.0];
stack palette[4] = [0xFF0000, 0x00FF00, 0x0000FF, 0xFFFFFF];

// 3. Stack buffer of structs
stack path[8] = Vec3(0.0, 0.0, 0.0);

// 4. Indexing & struct field mutation
buffer[0] = 42;
coords[2] = coords[0] + coords[1];
path[1].x = 15.5;
```

---

### 3. Functions & Built-in Operations

Regular functions are declared with `def`. The return type (`auto` or `void`) is determined automatically by the presence of a `return` statement.

```sclt
def calc_boost(base, bonus):
    return base + bonus;
```

#### Input, Output & String Interpolation

| Operation | Description |
|-----------|-------------|
| `print(a, b, ...);` | Output via `std::cout` followed by a newline. Supports f-strings: `print(f"Processed: {item}");` |
| `print();` | Prints a blank line |
| `input(var);` | Reads into `var` via `std::cin >> var` (creates a `std::string` if the variable is not yet declared) |
| `input("Enter name: ");` | Displays a prompt and reads a line via `sclt_input(...)` |
| `input();` | Waits for a keypress (`std::cin.get()`) |

#### Built-in Math

Available without the `std::` prefix (headers `<cmath>`, `<numeric>`, `<algorithm>` are included automatically):

```text
pow, sqrt, cbrt, hypot, exp, exp2, log, log10, log2, abs,
fmod, ceil, floor, round, trunc, fma, gcd, lcm, clamp
```

---

### 4. Memory Management (`alloc`, `free`, `take`)

The transpiler tracks the state of every allocated variable and stream at compile time and **blocks compilation** on:

- memory/resource leaks
- Double-Free
- Use-After-Free
- Use-After-Move
- freeing stack arrays
- mismatched memory states across `if/elif/else` branches and `while/for` loops

```sclt
// Primitive, object, and array heap allocations
alloc counter = 1;
alloc player = Player(100);
alloc grid = int[64];

// Deallocation (transpiles to delete / delete[] and sets pointer to nullptr)
free counter;
free player;
free grid;
```

#### Ownership Transfer (`take`)

By default, passing a pointer to a function is treated as a **borrow** (read-only — calling `free`/`delete` inside the function is forbidden). If a function should take ownership and free the memory itself, prefix the parameter with `take`:

```sclt
create afunc destroy_entity(take entity):
    "cleanup" = spec("delete the object and release resources", entity);

alloc enemy = Enemy(50);
call afunc destroy_entity(enemy); // Ownership transferred; free enemy in main is no longer required
```

---

### 5. Abstract AI Blocks (`afunc`, `aclass`, `spec`)

> **Core feature of SCLT** — separating strict program structure from tasks delegated to AI (`// [AI_TASK: ...]`).

#### `create afunc` — Abstract Action Function

Generates a templated `void` function. Regular code can be mixed with `spec(...)` steps for the AI:

```sclt
create afunc move(direction, speed):
    "move" = spec("move the object in direction", direction);
    "speed" = spec("at speed", speed);
    print("move end");
```

Calling an abstract function:

```sclt
call afunc move(Vec2(0.0, -1.0), 15);
```

#### `create aclass` — Abstract Condition / Context

Generates a templated `bool` function. Only `spec(...)` steps are allowed inside its body:

```sclt
create aclass hold-down(key):
    "hold-down" = spec("check whether the key is held down", key);
```

Reactive condition call (transpiles to `if (hold_down("W")) { ... }`):

```sclt
call hold-down("W"):
    call afunc move(Vec2(0.0, -1.0), 15);
```

> **Note:** if an undeclared boolean variable is used in an `if` or `while` condition inside a `call <aclass>():` block (e.g. `if is_grounded:`), the transpiler automatically creates a context flag `bool is_grounded = false;` with an `[AI_TASK]` marker so the AI can bind it to actual state.

#### Releasing Abstract Entities

An abstract function or condition scope can be explicitly closed when no longer needed (calling it afterward triggers a compile-time error):

```sclt
free afunc move;
free aclass hold-down;
```

---

### 6. Branching, Loops & Modules

#### Conditionals & Logical Operators

Supports `if`, `elif`, `else` and readable boolean operators `and`, `or`, `not`:

```sclt
if speed > 20 and not is_paused:
    print("Fast");
elif speed > 0 or is_boosting:
    print("Normal");
else:
    print("Stopped");
```

#### Loops (`while`, `for ... in`, `break`, `continue`)

```sclt
while is_active:
    speed -= 1;

for i in range(0, 10, 2):
    print(i);

for item in items:
    if item < 0:
        continue;
    if item == 999:
        break;
    print(f"Item: {item}");
```

> The `range` function supports 1 (`range(stop)`), 2 (`range(start, stop)`), or 3 (`range(start, stop, step)`) arguments.

#### Module Imports (`import` & `from ... import ...`)

```sclt
import physics;
from math_utils import clamp_speed, normalize_vec;
```

- Includes `.cpp` (SCLT modules), `.hpp`, or `.h` files from the `extension/` directory next to the application (or falls back to a standard system header).
- Selective `from <module> import <symbols>;` bundles only the requested declarations into the generated C++ skeleton while preserving clean modular imports when decompiling back to SCLT.

---

### 7. File System Operations

SCLT includes built-in helpers for reading, writing, and searching files (automatically includes `<fstream>` and `<filesystem>`):

```sclt
// High-level file helpers
write_file("app.log", "Session started\n");
append_file("app.log", "Status: OK\n");

if file_exists("app.log"):
    content = read_file("app.log");
    lines = read_lines("app.log");
    for line in lines:
        if contains(line, "OK"):
            print(f"Matched: {line}");

// Directory file search
logs = find_files("logs/", ".txt");

// Managed file stream with compile-time leak tracking (alloc / free)
alloc stream = file("app.log", "r");
first_line = read_line(stream);
free stream;
```

---

### 8. IDE Workflow

| Step | Action | Description |
|:---:|--------|-------------|
| **1** | **Write Code** | Create a file in the editor (`New` / `Ctrl+N`, opens with the starter template by default). Project files are stored in `total/` (toggle the sidebar with `files` or `Ctrl+B`). |
| **2** | **F5 (Check)** | Animated line-by-line syntax and memory/resource-leak check without modifying the editor buffer. |
| **3** | **Comp** | Transpile SCLT line-by-line into a C++17 skeleton and automatically copy the generated code to the clipboard. |
| **4** | **Prompt** | Copy ready-to-use system instructions for AI (`copy comp` for filling in a skeleton, `copy decomp` for converting plain C++ into SCLT). |
| **5** | **Analysis** | Comparison window for `input cpp` (skeleton) and `output cpp` (AI response). The inspector checks `#include` preservation, struct/signature integrity, absence of `goto` and C-style memory calls (`malloc`/`free`), and `take` ownership rules (`new`/`delete`), outputting a **trust score (0–100)**. |
| **6** | **Decomp** | Reverse-transpile C++17 code back into SCLT syntax. |
| **7** | **Run (Ctrl+R)** | Compile and run the active file using the external compiler or runtime linked to the current language package. |

---

### 9. Settings, Language Packages & External Compilers

The **Settings** button in the toolbar opens the configuration window:

- Switch the IDE and compiler diagnostic language between `eng` and `ru` (saved in `ide/config.txt`)
- Import new target language generator packages from `.zip` archives into `langs/<package_name>/` (each package contains `config`, `log.py`, and the `lang/` subpackage)
- Link external compilers or interpreters (`g++`, `clang++`, `python`) per language package for one-click execution via `Run (Ctrl+R)`

---


<img src="assets/win.svg" width="300" alt="Windows">

**Standalone executable requires no Python installation or external dependencies**

Includes: `SCLT.exe`, `total/`, `extension/`, `langs/`, IDE configs

[![Download](https://img.shields.io/badge/Download-SCLT_Setup.exe-blue?style=for-the-badge)](https://github.com/ilyakirov435-coder/SCLT/blob/main/release/SCLT_Setup.exe)


