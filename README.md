<div align="center">

![SCLT lange](assets/banner.svg)

# SCLT Lang
</div>

Declarative DSL and minimal IDE for generating memory-safe C++17 skeletons with AI task markers and post-generation verification (with a modular architecture easily extensible to other target languages).

## SCLT Documentation

**SCLT** is a declarative domain-specific language (DSL) and development environment for generating memory-safe C++17 skeletons intended for AI completion, designed with a modular architecture for easy modification and extension to other target languages. It lets you define architecture, abstract actions, and strict memory ownership rules, while a built-in inspector verifies AI-generated code for leaks and contract compliance.

---

## Basic Syntax Rules

* **Indentation:** strictly **4 spaces** for nested blocks.
* **Line Endings:**
  * Single statements end with a semicolon `;`.
  * Block headers (`def`, `CREATE`, `CALL AC`, `if`, `else`, `while`, `for`) end with a colon `:`.
* **Comments:** single-line comments start with `//`.
* **Identifiers:** hyphens are supported in identifier names (e.g., `hold-down`) and are automatically converted to underscores (`hold_down`) when transpiled to C++.

---

## 1. Variables & Types

Types are inferred automatically upon first assignment:

```sclt
count = 10;                  // int
speed = 15.5;                // double
title = "SCLT Engine";       // std::string
is_active = true;            // bool
pos2d = Vec2{0.0, -1.0};     // Vec2 {0.0, -1.0}
pos3d = Vec3{1.0, 2.0, 3.0}; // Vec3 {1.0, 2.0, 3.0}
```

* **`Vec2{x, y}`** and **`Vec3{x, y, z}`** (the third argument is optional and defaults to `0.0`) automatically include `struct Vec2` and `struct Vec3` definitions in the generated C++ file when used.
* Compound assignments are supported: `+=`, `-=`, `*=`, `/=`, `%=`.

---

## 2. Functions & Built-in Operations

Regular functions are declared using the `def` keyword. The return type (`auto` or `void`) is automatically determined by the presence of a `return` statement.

```sclt
def calc_boost(base, bonus):
    return base + bonus;
```

### Input & Output
* **`print(a, b, ...);`** — outputs values via `std::cout` followed by a newline. An empty call `print();` prints a blank line.
* **`input(var);`** — reads input into `var` via `std::cin >> var` (creates a `std::string` if the variable is not yet declared).
* **`input("Enter name: ");`** — displays a prompt and reads a line using the built-in `sclt_input(...)` helper. An empty call `input();` waits for a keypress (`std::cin.get()`).

### Built-in Math
Standard math functions are available without the `std::` prefix (required headers `<cmath>`, `<numeric>`, and `<algorithm>` are included automatically):
`pow`, `sqrt`, `cbrt`, `hypot`, `exp`, `exp2`, `log`, `log10`, `log2`, `abs`, `fmod`, `ceil`, `floor`, `round`, `trunc`, `fma`, `gcd`, `lcm`, `clamp`.

---

## 3. Memory Management (`ALLOC`, `FREE`, `take`)

The transpiler tracks the state of every allocated variable at compile time and blocks compilation on **memory leaks**, **Double-Free**, **Use-After-Free**, **Use-After-Move**, or mismatched memory states across `if/else` branches and `while`/`for` loops.

```sclt
// Object allocation (transpiles to new Player(100))
ALLOC player = Player(100);

// Array allocation (transpiles to new int)
ALLOC grid = int;

// Memory deallocation (transpiles to delete / delete and sets pointer to nullptr)
FREE player;
FREE grid;
```

### Ownership Transfer (`take`)
By default, passing a pointer to a function is treated as a borrow (read-only — calling `delete` inside the function is forbidden). If a function should take ownership and free the memory itself, prefix the parameter with `take`:

```sclt
CREATE AF destroy_entity(take entity):
    "cleanup" = arg("delete the object and release resources", entity);

ALLOC enemy = Enemy(50);
CALL AF destroy_entity(enemy); // Ownership transferred; FREE enemy in main is no longer required
```

---

## 4. Abstract AI Blocks (`AF` and `AC`)

The core feature of SCLT is separating strict program structure from tasks delegated to an AI (`// [AI_TASK: ...]`).

### `CREATE AF` — Action Function
Generates a templated `void` function. You can mix regular code with `arg(...)` steps for the AI to implement:

```sclt
CREATE AF move(direction, speed):
    "move" = arg("move the object in direction", direction);
    "speed" = arg("at speed", speed);
    print("move end");
```

Calling an action:
```sclt
CALL AF move(Vec2{0.0, -1.0}, 15);
```

### `CREATE AC` — Action Condition
Generates a templated `bool` function. Only `arg(...)` condition steps are allowed inside its body:

```sclt
CREATE AC hold-down(key):
    "hold-down" = arg("check whether the key is held down", key);
```

Reactive condition call (transpiles to an `if (hold_down("W")) { ... }` block):
```sclt
CALL AC hold-down("W"):
    CALL AF move(Vec2{0.0, -1.0}, 15);
```

*Note:* If an undeclared boolean variable is used in an `if` or `while` condition inside a `CALL AC` block (e.g., `if is_grounded:`), the transpiler automatically creates a context flag `bool is_grounded = false;` with an `[AI_TASK]` marker so the AI can bind it to actual state.

---

## 5. Branching, Loops & Modules

### Conditionals & Loops
```sclt
if speed > 20:
    print("Fast");
else:
    print("Normal");

while is_active:
    speed -= 1;

for i in range(0, 10, 2):
    print(i);
```
*The `range` function supports 1 (`range(stop)`), 2 (`range(start, stop)`), or 3 (`range(start, stop, step)`) arguments.*

### Module Imports
```sclt
import physics;
```
Includes `.cpp`, `.hpp`, or `.h` files from the `extension/` directory next to the application (or falls back to a standard system header `#include <physics>`).

---

## 6. IDE Workflow

1. **Write Code** — create a file in the editor (`New` / `Ctrl+N`, opens with the starter template by default). Project files are stored in the `total/` directory (toggle the sidebar with `files` or `Ctrl+B`).
2. **`F5` (Check)** — run a quick syntax and memory-leak check without modifying the editor buffer.
3. **`Comp`** — transpile SCLT line-by-line into a C++17 skeleton and automatically copy the generated code to the clipboard.
4. **`Prompt`** — copy ready-to-use system instructions for an AI (`copy comp` for filling in a skeleton, or `copy decomp` for converting plain C++ into SCLT).
5. **`Analysis`** — open the comparison window for `input cpp` (skeleton) and `output cpp` (AI response). The inspector checks `#include` preservation, struct/signature integrity, absence of `goto` and C-style memory calls (`malloc`/`free`), and `take` ownership rules (`new`/`delete`), outputting a trust score (`0–100`).
6. **`Decomp`** — reverse-transpile C++17 code back into SCLT syntax.

### Configuration & Extensibility (`ide/config.txt`)
The `ide/config.txt` file configures the active target language generator (from `langs/<generator_name>/`) and the UI/error message language (`eng` or `ru`):

```text
cpp = genCpp
LANG: eng
```

---
<img src="assets/win.svg" width="300" alt="Windows">

The standalone Windows executable requires no Python installation or external dependencies:

1. [Download **`SCLT.exe`** from the **`str/win-bild`** folder in the repository][(https://github.com/ilyakirov435-coder/SCLT/blob/main/src/win-build/SCLT.exe).](https://github.com/ilyakirov435-coder/SCLT/blob/main/release/SCLT_Setup.exe)
2. Place `SCLT.exe` in any convenient directory (a `total/` workspace folder for your files will be created next to it automatically on first launch).
3. Run `SCLT.exe`.
---
<img src="assets/linux.svg" width="300" alt="Linux">

Sorry, this will be added in the future. :(
