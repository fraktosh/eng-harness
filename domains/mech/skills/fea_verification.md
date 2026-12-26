1. Question and quantity of interest (QoI) before modeling. Hand estimate of the QoI first.
2. Idealization: 1D/2D/shell/solid, symmetry, features removed, linear or nonlinear (contact, plastic, large deflection) with reason.
3. Boundary conditions: justify each against the real support; remove rigid-body modes without over-constraining.
4. Elements: type and order. Avoid linear tets in bending; watch shear and volumetric locking.
5. Convergence: at least 3 meshes, constant refinement ratio r; report observed order p and GCI for the QoI. Stress at sharp re-entrant corners or point loads diverges: use a fillet, hot-spot, or J-integral instead.
6. Checks: reactions = loads, energy balance, hourglass energy <5%, deformed shape, residuals plus monitored QoI for CFD.
7. Validate against test or benchmark; separate numerical, input, and model error.
