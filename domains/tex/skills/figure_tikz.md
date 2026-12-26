1. State the message of the figure; choose block diagram, schematic, or plot.
2. Preamble: only the libraries used (positioning, arrows.meta, calc); \pgfplotsset{compat=1.18}.
3. TikZ: define styles once; place nodes relatively (right=of a), not by absolute coordinates; name nodes by role; route with -| and |-.
4. PGFPlots: data from a file with \addplot table; axis labels with units; set width=\columnwidth; error bars where data has uncertainty; legend off the data.
5. Distinguish series by marker or dash as well as color; use a colorblind-safe palette; must survive grayscale.
6. Text no smaller than about 7 pt at final width; never \resizebox a plot.
7. Many points (>5k): downsample or externalize.
Output: standalone document that compiles, then the figure environment with caption and label.
