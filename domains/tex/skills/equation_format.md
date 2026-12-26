1. Build a symbol table: symbol, meaning, unit, first use. Resolve clashes and unused symbols.
2. Choose the environment: one line, equation; aligned steps, align with &=; one number for several lines, split inside equation; cases for branches.
3. Number only equations that are referenced. Break long lines before a relation or binary operator.
4. Use \left \right only when needed, else \bigl \bigr. Differentials \mathrm{d}x with \, before them. Text in math: \text.
5. Define each symbol immediately after first use ("where ..."). Repeated notation goes into \newcommand with a semantic name.
6. Do not alter the mathematics. Report suspected errors separately.
Output: one code block, then the symbol table.
