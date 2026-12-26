1. Extract the spec: inputs, outputs, shapes, units, frames, rates, hyperparameters. Tag each value [paper], [cited], or [assumed].
2. Map every equation to one function. List symbols against variable names.
3. List what the paper leaves open (initialization, tolerances, boundary cases, discretization) and choose defaults.
4. Write minimal typed code: pure functions first, I/O last, seeded randomness, no unused options.
5. Tests: one analytic case, one invariant (energy, symmetry, norm), one figure or table value from the paper with a tolerance.
6. State expected cost per step and whether it meets the required rate.
7. Report differences from the paper. Never claim reproduction without a matching number.
