1. Extract clock/reset, latency, handshakes, widths, signedness, and legal input assumptions from the specification.
2. Review elaboration and lint diagnostics. Check reset release and clock-domain crossings. Simulate nominal, boundary, and backpressure cases with assertions and a reference or scoreboard.
3. For formal checks, record properties, environmental assumptions, and bound or proof method. Check covers for vacuity and retain failing traces.
4. Report the tool and inputs, earliest failing cycle, expected versus observed values, and closure criteria for each finding.
