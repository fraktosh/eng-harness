1. Record circuit, backend, qubit and classical-bit order, seed, shots, and whether a noise model is used.
2. Start with a small ideal reference. Compare the transpiled circuit against it using expected states or measurement distributions, with stated tolerances.
3. For noisy simulation record layout, basis gates, circuit depth, and noise assumptions. Report sampling uncertainty and compare with the ideal baseline.
4. Retain the circuit and configuration as evidence. Label results by simulator and distinguish predictions from hardware measurements.
