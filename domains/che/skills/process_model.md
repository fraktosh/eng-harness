1. Goal and decision the model supports; choose the simplest adequate fidelity (shortcut, lumped, 1-D, CFD).
2. Degrees of freedom: unknowns - independent equations = specs needed. List the specs.
3. Property method and why; source for each parameter.
4. Equations: balances, rate or equilibrium relations, constitutive laws, constraints (T, P, flammability, ΔT_min).
5. Solution: tear streams, scaling, initial guess, solver, tolerance. For exothermic reactors check multiple steady states and runaway.
6. Verify: balance closure <0.1%, limiting case, hand estimate. Validate against data not used in fitting.
7. Sensitivity of the result to the three least certain inputs.
Output: spec table, equations, result table with units, sensitivity table.
