<div align="center">

![SCLT Lang](assets/banner.svg)

**Declarative DSL and minimal IDE for generating memory-safe C++17 skeletons with AI task markers and post-generation verification**

[![C++17](https://img.shields.io/badge/C++-17-ffcc00?labelColor=aa0044)](https://en.cppreference.com/w/cpp/17)
[![Python](https://img.shields.io/badge/Python-3.10%2B-ffcc00?labelColor=aa0044)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-mit--no--claude-ffcc00?labelColor=aa0044)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows-ffcc00?labelColor=aa0044)]()
[![Status](https://img.shields.io/badge/status-active-ffcc00?labelColor=aa0044)]()
</div>

---
**SCLT** (**S**keleton **C**ode & **L**ogic **T**ranslator) is a lightweight DSL that compiles to C++ and runs in an interactive console (**DCL**). Built for **AI-assisted development**: write concise logic in DSL, and the compiler generates a C++ skeleton with `AI_TASK` / `AI_EVAL` markers for AI completion.

## Features
- **DSL → C++ Compiler & Decompiler** — two-way translation with syntax and memory analysis.
- **DCL Simulator** — interactive console to run and test DSL scripts directly.
- **AI Markers** — native `arg()` prompts and interactive `1/0` AI conditions.
- **Extensible Architecture** — custom target language packages, external C++ modules, and themes.

> **Documentation**
> Full syntax, examples, hotkeys, and package guides are available in the **[SCLT Wiki](https://github.com/ilyakirov435-coder/SCLT/wiki)**.


---



<img src="assets/win.svg" width="300" alt="Windows">

**Standalone executable requires no Python installation or external dependencies**

Includes: `SCLT.exe`, `total/`, `extension/`, `langs/`, IDE configs

[![Download](https://img.shields.io/badge/Download-SCLT_Setup.exe-aa0044?style=for-the-badge)](https://github.com/ilyakirov435-coder/SCLT/blob/main/release/SCLT_Setup_0.0.3.exe)

